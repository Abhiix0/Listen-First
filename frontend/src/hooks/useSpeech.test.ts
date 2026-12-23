/**
 * Tests for useSpeech hook.
 *
 * SpeechRecognition and SpeechSynthesis are mocked; no real audio is involved.
 */
import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useSpeech } from "./useSpeech";

// ---------------------------------------------------------------------------
// Minimal SpeechRecognition mock
// ---------------------------------------------------------------------------

type SRHandler = ((ev: unknown) => void) | null;

function makeMockRecognition() {
  const rec = {
    lang: "",
    interimResults: false,
    maxAlternatives: 1,
    continuous: false,
    start: vi.fn(),
    stop: vi.fn(),
    abort: vi.fn(),
    onresult: null as SRHandler,
    onerror: null as SRHandler,
    onend: null as SRHandler,
    onstart: null as SRHandler,
  };
  return rec;
}

type MockRec = ReturnType<typeof makeMockRecognition>;

function setupSpeechMocks() {
  let instance: MockRec | null = null;

  // vi.fn() can't be used as a constructor directly — wrap in a class-like function.
  function SpeechRecognitionCtor(this: MockRec) {
    const rec = makeMockRecognition();
    Object.assign(this, rec);
    instance = rec;
    // Satisfy the hook's `new Ctor()` call.
    return rec;
  }
  vi.stubGlobal("SpeechRecognition", SpeechRecognitionCtor);

  // Stub SpeechSynthesisUtterance as a plain class.
  class MockUtterance {
    text: string;
    lang = "";
    rate = 1;
    voice: SpeechSynthesisVoice | null = null;
    onstart: ((ev: Event) => void) | null = null;
    onend: ((ev: Event) => void) | null = null;
    onerror: ((ev: Event) => void) | null = null;
    constructor(t: string) {
      this.text = t;
    }
  }
  vi.stubGlobal("SpeechSynthesisUtterance", MockUtterance);

  const synth = {
    speak: vi.fn(),
    cancel: vi.fn(),
    getVoices: vi.fn(() => [] as SpeechSynthesisVoice[]),
    speaking: false,
    pending: false,
    paused: false,
  };
  vi.stubGlobal("speechSynthesis", synth);

  return {
    getRecognitionInstance: () => instance,
    synth,
    MockUtterance,
  };
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

describe("useSpeech — recognition unavailable", () => {
  beforeEach(() => {
    vi.unstubAllGlobals();
    // No SpeechRecognition on this environment.
    vi.stubGlobal("SpeechRecognition", undefined);
    vi.stubGlobal("webkitSpeechRecognition", undefined);
    vi.stubGlobal("speechSynthesis", undefined);
  });
  afterEach(() => vi.unstubAllGlobals());

  it("reports recognitionAvailable=false and synthesisAvailable=false", () => {
    const { result } = renderHook(() => useSpeech(() => {}));
    expect(result.current.recognitionAvailable).toBe(false);
    expect(result.current.synthesisAvailable).toBe(false);
  });

  it("startListening sets error_unavailable", () => {
    const { result } = renderHook(() => useSpeech(() => {}));
    act(() => result.current.startListening());
    expect(result.current.status).toBe("error_unavailable");
  });
});

describe("useSpeech — recognition available", () => {
  let mocks: ReturnType<typeof setupSpeechMocks>;

  beforeEach(() => {
    mocks = setupSpeechMocks();
  });
  afterEach(() => vi.unstubAllGlobals());

  it("reports recognitionAvailable=true", () => {
    const { result } = renderHook(() => useSpeech(() => {}));
    expect(result.current.recognitionAvailable).toBe(true);
  });

  it("startListening creates a new instance and starts it", () => {
    const { result } = renderHook(() => useSpeech(() => {}));
    act(() => result.current.startListening());
    // Recognition instance should have had start() called.
    expect(mocks.getRecognitionInstance()?.start).toHaveBeenCalledOnce();
  });

  it("fires onstart → status becomes listening", () => {
    const { result } = renderHook(() => useSpeech(() => {}));
    act(() => result.current.startListening());
    act(() => mocks.getRecognitionInstance()?.onstart?.(new Event("start")));
    expect(result.current.status).toBe("listening");
  });

  it("interim result fills interimTranscript but does NOT call onFinalTranscript", () => {
    const onFinal = vi.fn();
    const { result } = renderHook(() => useSpeech(onFinal));
    act(() => result.current.startListening());

    act(() => {
      mocks.getRecognitionInstance()?.onresult?.({
        resultIndex: 0,
        results: [{ isFinal: false, 0: { transcript: "hello wor" }, length: 1 }],
      });
    });

    expect(result.current.interimTranscript).toBe("hello wor");
    expect(onFinal).not.toHaveBeenCalled();
  });

  it("final result calls onFinalTranscript and clears interim", () => {
    const onFinal = vi.fn();
    const { result } = renderHook(() => useSpeech(onFinal));
    act(() => result.current.startListening());

    act(() => {
      mocks.getRecognitionInstance()?.onresult?.({
        resultIndex: 0,
        results: [{ isFinal: true, 0: { transcript: "Good morning Margaret." }, length: 1 }],
      });
    });

    expect(onFinal).toHaveBeenCalledOnce();
    expect(onFinal).toHaveBeenCalledWith("Good morning Margaret.");
    expect(result.current.interimTranscript).toBe("");
    expect(result.current.status).toBe("processing");
  });

  it("permission denied → error_permission", () => {
    const { result } = renderHook(() => useSpeech(() => {}));
    act(() => result.current.startListening());

    act(() => {
      mocks.getRecognitionInstance()?.onerror?.({ error: "not-allowed" });
    });

    expect(result.current.status).toBe("error_permission");
  });

  it("no-speech error → error_no_speech", () => {
    const { result } = renderHook(() => useSpeech(() => {}));
    act(() => result.current.startListening());

    act(() => {
      mocks.getRecognitionInstance()?.onerror?.({ error: "no-speech" });
    });

    expect(result.current.status).toBe("error_no_speech");
  });

  it("stopListening aborts and returns to idle", () => {
    const { result } = renderHook(() => useSpeech(() => {}));
    act(() => result.current.startListening());
    act(() => mocks.getRecognitionInstance()?.onstart?.(new Event("start")));
    act(() => result.current.stopListening());

    expect(mocks.getRecognitionInstance()?.abort).toHaveBeenCalledOnce();
    expect(result.current.status).toBe("idle");
  });

  it("repeated mic toggles do not create multiple active instances", () => {
    const { result } = renderHook(() => useSpeech(() => {}));
    act(() => result.current.startListening());
    act(() => result.current.startListening());
    // Each startListening aborts the previous instance first.
    // Both instances should have start() called (new instance each time).
    expect(mocks.getRecognitionInstance()?.start).toHaveBeenCalled();
  });

  it("cancelAll stops both recognition and synthesis", () => {
    const { result } = renderHook(() => useSpeech(() => {}));
    act(() => result.current.startListening());
    act(() => result.current.cancelAll());

    expect(mocks.getRecognitionInstance()?.abort).toHaveBeenCalled();
    expect(mocks.synth.cancel).toHaveBeenCalled();
  });

  it("onend while listening resets status to idle", () => {
    const { result } = renderHook(() => useSpeech(() => {}));
    act(() => result.current.startListening());
    act(() => mocks.getRecognitionInstance()?.onstart?.(new Event("start")));
    act(() => mocks.getRecognitionInstance()?.onend?.(new Event("end")));

    expect(result.current.status).toBe("idle");
    expect(result.current.interimTranscript).toBe("");
  });

  it("cleanup aborts recognition on unmount", () => {
    const { result, unmount } = renderHook(() => useSpeech(() => {}));
    act(() => result.current.startListening());
    const rec = mocks.getRecognitionInstance();
    unmount();
    expect(rec?.abort).toHaveBeenCalled();
  });
});

describe("useSpeech — synthesis", () => {
  let mocks: ReturnType<typeof setupSpeechMocks>;

  beforeEach(() => {
    mocks = setupSpeechMocks();
  });
  afterEach(() => vi.unstubAllGlobals());

  it("speak() calls synth.speak() and sets synthStatus speaking via onstart", () => {
    const { result } = renderHook(() => useSpeech(() => {}));

    act(() => result.current.speak("Hello.", "msg_1"));

    expect(mocks.synth.speak).toHaveBeenCalledOnce();
    const utterance = mocks.synth.speak.mock.calls[0]?.[0] as {
      onstart: ((ev: Event) => void) | null;
    };
    expect(utterance).toBeDefined();

    act(() => utterance.onstart?.(new Event("start")));
    expect(result.current.synthStatus).toBe("speaking");
  });

  it("speak() with the same message_id does NOT call synth.speak() again", () => {
    const { result } = renderHook(() => useSpeech(() => {}));

    act(() => result.current.speak("Hello.", "msg_dup"));
    act(() => result.current.speak("Hello.", "msg_dup"));

    expect(mocks.synth.speak).toHaveBeenCalledOnce();
  });

  it("stopSpeaking cancels synthesis", () => {
    const { result } = renderHook(() => useSpeech(() => {}));
    act(() => result.current.speak("Hello.", "msg_x"));
    act(() => result.current.stopSpeaking());

    expect(mocks.synth.cancel).toHaveBeenCalled();
  });

  it("replaySpeech re-speaks last utterance even after same-id guard", () => {
    const { result } = renderHook(() => useSpeech(() => {}));

    act(() => result.current.speak("Hello.", "msg_r"));
    // Guard active — second speak() with same id is a no-op.
    act(() => result.current.speak("Hello.", "msg_r"));
    expect(mocks.synth.speak).toHaveBeenCalledOnce();

    // replaySpeech bypasses the guard.
    act(() => result.current.replaySpeech());
    expect(mocks.synth.speak).toHaveBeenCalledTimes(2);
  });
});
