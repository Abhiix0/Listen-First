/**
 * Browser speech recognition and speech synthesis.
 *
 * API philosophy
 * ──────────────
 * - Both features are progressive enhancements. Text input is always the
 *   primary path. useSpeech returns `recognitionAvailable` / `synthesisAvailable`
 *   so callers can render the voice controls only when the platform supports them.
 *
 * SpeechRecognition
 * ─────────────────
 * - Feature-detected via SpeechRecognition / webkitSpeechRecognition; never
 *   accessed as `any`.
 * - Started ONLY on explicit user gesture; never on mount.
 * - Interim results fill an editable draft (displayed to the user); they are
 *   NEVER submitted automatically. Only `startListening()` → learner reviews →
 *   explicit send causes submission.
 * - One instance per hook lifetime; recreated on each startListening call to
 *   avoid Safari's single-use constraint.
 * - Automatically stopped when synthesis starts (echo prevention) and on
 *   unmount, route change, support request, and session end.
 * - Permission denial, insecure-context errors, and no-speech timeouts are
 *   surfaced as typed `SpeechStatus` values, not exceptions.
 * - Continuous mode is false; each activation captures one utterance then
 *   stops. This avoids hidden background recording.
 * - Disclaimer: Browser speech recognition may contact a vendor service and
 *   requires internet and microphone permission. No audio is sent to the MARGARET
 *   backend.
 *
 * SpeechSynthesis
 * ───────────────
 * - Feature-detected via `window.speechSynthesis`.
 * - Speaks the latest accepted Margaret reply only after an explicit gesture
 *   chain (the reply arrives via submit → server → state update).
 * - Cancels any prior utterance before starting a new one.
 * - Disables recognition while speaking (echo prevention).
 * - Stale-message guard: tracks the message_id of the last spoken utterance
 *   so rerenders and retries never re-speak the same message.
 * - Cleans up on unmount.
 * - No claim that this voice sounds like any real person.
 * - autoplay-restriction handling: if the browser's first-gesture requirement
 *   blocks synthesis, `synthesisBlocked` becomes true and a manual replay
 *   button is offered.
 */

import {
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export type SpeechStatus =
  | "idle"
  | "requesting"
  | "listening"
  | "processing"
  | "error_permission"
  | "error_no_speech"
  | "error_unavailable"
  | "error_other";

export type SynthStatus =
  | "idle"
  | "speaking"
  | "done"
  | "error"
  | "blocked";   // autoplay policy prevented automatic speech

export interface SpeechState {
  recognitionAvailable: boolean;
  synthesisAvailable: boolean;
  status: SpeechStatus;
  synthStatus: SynthStatus;
  interimTranscript: string;   // shown in the composer while listening
  synthesisBlocked: boolean;   // true when autoplay policy fired
}

export interface SpeechActions {
  startListening: () => void;
  stopListening: () => void;
  cancelAll: () => void;        // stop recognition AND synthesis immediately
  speak: (text: string, messageId: string) => void;
  stopSpeaking: () => void;
  replaySpeech: () => void;    // manual replay after autoplay block
}

// ---------------------------------------------------------------------------
// SpeechRecognition narrow interface
// (Avoids `any`; covers what we actually use)
// ---------------------------------------------------------------------------

interface NarrowSpeechResult {
  readonly isFinal: boolean;
  readonly [index: number]: { readonly transcript: string };
}

interface NarrowSpeechResultList {
  readonly length: number;
  readonly [index: number]: NarrowSpeechResult;
}

interface NarrowSpeechRecognitionEvent extends Event {
  readonly results: NarrowSpeechResultList;
  readonly resultIndex: number;
}

interface NarrowSpeechRecognitionErrorEvent extends Event {
  readonly error: string;
}

interface NarrowSpeechRecognition extends EventTarget {
  lang: string;
  interimResults: boolean;
  maxAlternatives: number;
  continuous: boolean;
  start(): void;
  stop(): void;
  abort(): void;
  onresult: ((ev: NarrowSpeechRecognitionEvent) => void) | null;
  onerror: ((ev: NarrowSpeechRecognitionErrorEvent) => void) | null;
  onend: ((ev: Event) => void) | null;
  onstart: ((ev: Event) => void) | null;
}

type SpeechRecognitionCtor = new () => NarrowSpeechRecognition;

function getSpeechRecognitionCtor(): SpeechRecognitionCtor | null {
  const w = window as unknown as Record<string, unknown>;
  const Ctor =
    (w["SpeechRecognition"] as SpeechRecognitionCtor | undefined) ??
    (w["webkitSpeechRecognition"] as SpeechRecognitionCtor | undefined) ??
    null;
  return Ctor;
}

// ---------------------------------------------------------------------------
// Hook
// ---------------------------------------------------------------------------

export function useSpeech(
  onFinalTranscript: (text: string) => void,
): SpeechState & SpeechActions {
  const recognitionCtor = useRef<SpeechRecognitionCtor | null>(null);
  const recognitionRef = useRef<NarrowSpeechRecognition | null>(null);
  const synthRef = useRef<SpeechSynthesis | null>(null);
  const lastSpokenIdRef = useRef<string>("");
  const lastUtteranceRef = useRef<{ text: string; id: string } | null>(null);

  const [state, setState] = useState<SpeechState>(() => {
    const hasRecog = typeof window !== "undefined" && Boolean(getSpeechRecognitionCtor());
    const hasSynth = typeof window !== "undefined" && Boolean(window.speechSynthesis);
    return {
      recognitionAvailable: hasRecog,
      synthesisAvailable: hasSynth,
      status: "idle",
      synthStatus: "idle",
      interimTranscript: "",
      synthesisBlocked: false,
    };
  });

  const stateRef = useRef(state);
  stateRef.current = state;

  // Initialise refs once.
  useEffect(() => {
    recognitionCtor.current = getSpeechRecognitionCtor();
    synthRef.current = typeof window !== "undefined" ? (window.speechSynthesis ?? null) : null;
  }, []);

  // ── Recognition ────────────────────────────────────────────────────

  const stopListening = useCallback(() => {
    if (recognitionRef.current) {
      recognitionRef.current.abort();
      recognitionRef.current = null;
    }
    setState((prev) =>
      prev.status === "idle" ? prev : { ...prev, status: "idle", interimTranscript: "" },
    );
  }, []);

  const startListening = useCallback(() => {
    const Ctor = recognitionCtor.current;
    if (!Ctor) {
      setState((prev) => ({ ...prev, status: "error_unavailable" }));
      return;
    }
    // Stop any current instance first.
    if (recognitionRef.current) {
      recognitionRef.current.abort();
      recognitionRef.current = null;
    }
    // Stop synthesis (echo prevention).
    if (synthRef.current) {
      synthRef.current.cancel();
    }

    setState((prev) => ({
      ...prev,
      status: "requesting",
      interimTranscript: "",
      synthStatus: "idle",
    }));

    const rec = new Ctor();
    rec.lang = "en-GB";
    rec.interimResults = true;
    rec.maxAlternatives = 1;
    rec.continuous = false;

    rec.onstart = () => {
      setState((prev) => ({ ...prev, status: "listening" }));
    };

    rec.onresult = (ev: NarrowSpeechRecognitionEvent) => {
      let interim = "";
      let final = "";
      for (let i = ev.resultIndex; i < ev.results.length; i++) {
        const r = ev.results[i];
        const text = r[0]?.transcript ?? "";
        if (r.isFinal) {
          final += text;
        } else {
          interim += text;
        }
      }
      if (final) {
        setState((prev) => ({
          ...prev,
          status: "processing",
          interimTranscript: "",
        }));
        onFinalTranscript(final.trim());
      } else {
        setState((prev) => ({ ...prev, interimTranscript: interim }));
      }
    };

    rec.onerror = (ev: NarrowSpeechRecognitionErrorEvent) => {
      const errMap: Record<string, SpeechStatus> = {
        "not-allowed": "error_permission",
        "service-not-allowed": "error_permission",
        "no-speech": "error_no_speech",
        "audio-capture": "error_unavailable",
      };
      const mapped = errMap[ev.error] ?? "error_other";
      setState((prev) => ({
        ...prev,
        status: mapped,
        interimTranscript: "",
      }));
    };

    rec.onend = () => {
      setState((prev) =>
        prev.status === "listening" || prev.status === "processing"
          ? { ...prev, status: "idle", interimTranscript: "" }
          : prev,
      );
      recognitionRef.current = null;
    };

    recognitionRef.current = rec;
    try {
      rec.start();
    } catch {
      setState((prev) => ({ ...prev, status: "error_other" }));
    }
  }, [onFinalTranscript]);

  // ── Synthesis ──────────────────────────────────────────────────────

  const stopSpeaking = useCallback(() => {
    synthRef.current?.cancel();
    setState((prev) =>
      prev.synthStatus === "idle" && !prev.synthesisBlocked ? prev : { ...prev, synthStatus: "idle", synthesisBlocked: false },
    );
  }, []);

  const speak = useCallback(
    (text: string, messageId: string) => {
      const synth = synthRef.current;
      if (!synth) return;
      if (lastSpokenIdRef.current === messageId) return; // already spoken; skip

      // Cancel any ongoing speech.
      synth.cancel();
      // Stop recognition (echo prevention).
      if (recognitionRef.current) {
        recognitionRef.current.abort();
        recognitionRef.current = null;
        setState((prev) => ({ ...prev, status: "idle", interimTranscript: "" }));
      }

      lastSpokenIdRef.current = messageId;
      lastUtteranceRef.current = { text, id: messageId };

      if (typeof SpeechSynthesisUtterance === "undefined") {
        setState((prev) => ({ ...prev, synthStatus: "error" }));
        return;
      }
      const utter = new SpeechSynthesisUtterance(text);      utter.lang = "en-GB";
      utter.rate = 0.9;

      // Choose voice: prefer female English voice, fall back to any English.
      const voices = synth.getVoices();
      const preferred =
        voices.find((v) => v.lang.startsWith("en") && /female|woman/i.test(v.name)) ??
        voices.find((v) => v.lang.startsWith("en")) ??
        voices[0] ??
        null;
      if (preferred) utter.voice = preferred;

      utter.onstart = () => {
        setState((prev) => ({ ...prev, synthStatus: "speaking", synthesisBlocked: false }));
      };
      utter.onend = () => {
        setState((prev) => ({ ...prev, synthStatus: "done" }));
      };
      utter.onerror = (ev) => {
        // "interrupted" is expected on explicit cancel; treat silently.
        if ((ev as SpeechSynthesisErrorEvent).error === "interrupted") {
          setState((prev) => ({ ...prev, synthStatus: "idle" }));
          return;
        }
        setState((prev) => ({ ...prev, synthStatus: "error" }));
      };

      setState((prev) => ({ ...prev, synthStatus: "idle" }));
      try {
        synth.speak(utter);
        // Check whether the browser queued but won't play (autoplay block).
        // The first onstart within 1 s confirms it ran; otherwise surface blocked.
        const blockedTimer = setTimeout(() => {
          if (stateRef.current.synthStatus !== "speaking") {
            setState((prev) => ({ ...prev, synthStatus: "blocked", synthesisBlocked: true }));
          }
        }, 1000);
        utter.onstart = () => {
          clearTimeout(blockedTimer);
          setState((prev) => ({ ...prev, synthStatus: "speaking", synthesisBlocked: false }));
        };
      } catch {
        setState((prev) => ({ ...prev, synthStatus: "error" }));
      }
    },
    [],
  );

  const replaySpeech = useCallback(() => {
    const last = lastUtteranceRef.current;
    if (!last) return;
    // Reset the guard so speak() will run.
    lastSpokenIdRef.current = "";
    speak(last.text, last.id);
  }, [speak]);

  const cancelAll = useCallback(() => {
    stopListening();
    stopSpeaking();
  }, [stopListening, stopSpeaking]);

  // Cleanup on unmount.
  useEffect(() => {
    return () => {
      recognitionRef.current?.abort();
      synthRef.current?.cancel();
    };
  }, []);

  return {
    ...state,
    startListening,
    stopListening,
    cancelAll,
    speak,
    stopSpeaking,
    replaySpeech,
  };
}
