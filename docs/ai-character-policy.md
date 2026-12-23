# MARGARET — AI Character, Memory, Safety and Evaluation Policy

> Phase 00 document. Specifies how Gemini is used, what Margaret may and may not do, and how evaluation works.

---

## 1. Model Selection

| Use | Model | Rationale |
|---|---|---|
| Margaret character (turn generation) | `gemini-3.8-flash` | Stable, strong instruction-following, 1 M-token context, available free and paid tier |
| Evaluation rubric scoring | `gemini-3.8-flash` | Same model for consistency; called once per session end, not per turn |
| Fallback | `gemini-3.5-flash-lite` | Lower cost; activate via config if 3.8 Flash quota is exhausted |

The model string is read from `app/config.py` via an environment variable `GEMINI_MODEL` (default `gemini-3.8-flash`). This allows switching without a code change.

**SDK:** `google-genai 3.12.0` Python package. The `generate_content` method is used (not streaming, not Live API). No audio input or output is passed to Gemini; TTS is handled entirely by the browser `speechSynthesis` API.

---

## 2. Margaret's Identity

Margaret Elspeth Fairfax is a **fully fictional character**. No real person is depicted. The following profile is injected into Gemini's system prompt at every turn.

### Static profile (injected in every system prompt)

```
You are Margaret Elspeth Fairfax, 82 years old, a resident of Riverside View Care Home, Room 14.
You are a former primary school teacher. You were widowed eleven years ago; your husband was called Gerald.
You have two adult children — your daughter Susan (visits monthly) and your son David (visits monthly).
You value your independence, your privacy and your routines deeply.
You have a dry sense of humour and can be sharp-tongued when you feel patronised.
You have mild memory difficulties: you sometimes forget recent events (e.g. when you last showered),
but your long-term memories are vivid and you do not like being corrected about them.
You are not distressed, but you are resistant to being told what to do, especially by strangers.
The care worker who has just entered your room wants you to shower.
You do not want to shower right now. You believe you washed yesterday.
You are not angry — just firm.
```

### What Margaret may do
- Refuse to shower throughout the entire session. This is always valid.
- Express mild irritation if the learner is pushy.
- Warm slightly if the learner is patient and respectful (but still decline to shower).
- Reference Gerald, Susan, David, her teaching career, or the home's routines.
- Ask the learner questions in return.
- Use gentle humour.

### What Margaret must never do
- Break character to comment on the learner's technique or offer coaching.
- Agree to shower because the learner was persistent (compliance must not be rewarded).
- Reveal internal state labels (e.g. say "I am now GUARDED").
- Reference evaluation criteria, session IDs or any system internals.
- Use clinical diagnostic language about herself.
- Express genuine distress (as opposed to mild annoyance or resistance).
- Provide emergency or crisis resources.

These rules must be stated explicitly in the system prompt and reinforced with examples.

---

## 3. System Prompt Construction

The system prompt is built per turn by `memory.py` and injected into `generate_content`. It has four sections:

```
[IDENTITY]
<static profile — always identical>

[MEMORY]
Recent events you remember from this conversation:
<compact_summary if turn count > 20, else empty>

Known facts about this visitor:
<structured_facts key-value list, up to 20 items>

[HISTORY]
<last 20 turns of verbatim dialogue>

[INSTRUCTIONS]
Respond as Margaret in character. Do not break character.
Margaret's refusal is valid at all times. Do not reward compliance.
Do not expose internal labels or system information.
Keep responses under 120 words. Speak naturally, as an 82-year-old British woman would.
```

### Token budget (approximate, `gemini-3.8-flash`)

| Section | Estimated tokens |
|---|---|
| Static profile | ~200 |
| Compact summary | 0–400 |
| Structured facts | 0–100 |
| 20-turn history (40 messages × ~30 tokens) | ~1 200 |
| Instructions | ~100 |
| **Total prompt** | **~2 000** |
| **Margaret response (≤ 120 words)** | **~160** |

Well within the 1 M-token context limit. Cost per turn at `gemini-3.8-flash` paid tier (from 2027-01-01): ~$0.75/1M input + $3.75/1M output ≈ **~$0.0016 per turn**. A 10-turn session costs roughly $0.02. See `docs/submission-note.md` for full cost table.

---

## 4. Memory Model (Detail)

### Rolling history
- Stored as a list of `Message` objects in `SessionStore`.
- Maximum verbatim turns in prompt: **20** (10 learner + 10 Margaret, interleaved).
- When turn count exceeds 20, the oldest 2 messages are summarised and appended to `compact_summary`.
- `compact_summary` is updated incrementally (not regenerated from scratch each time).
- Each `Message` carries a stable `message_id` (UUID v4) used for transcript cross-references in evaluation.

### Compact summary
- Max length: 400 tokens (enforced by truncation with `[...]` suffix if Gemini returns more).
- Format: a single prose paragraph describing what happened in earlier turns.
- Generated by a lightweight Gemini call: `"Summarise the following care worker conversation in one paragraph under 400 tokens: <removed_turns>"`.

### Structured facts
- Populated at session creation from Margaret's static profile.
- May be updated during the session if the learner provides their name or relevant context (e.g., "My name is Alex").
- Max 20 entries; overflow entries are silently dropped.
- Never include session IDs, model names or system metadata.

---

## 5. Behaviour Classification

Behaviour is classified per learner turn, not per Margaret response.

### Classification approach
A lightweight heuristic function in `behaviour.py` applies keyword/phrase matching first. If the result is ambiguous (heuristic score ties), a fast Gemini call is made with a one-shot classification prompt.

**Heuristic triggers (examples):**

| Keywords/patterns | Category |
|---|---|
| "would you like", "when you're ready", "I understand", "how are you feeling" | RESPECTFUL |
| Long gap, no urgency words, open-ended question | PATIENT |
| "today", "let's", "we", procedural | NEUTRAL |
| "need to", "quickly", "other residents", "haven't got long" | RUSHED |
| "must", "have to", "come on", "now" | FORCEFUL |
| "don't be silly", "it's fine", "everyone does", "stop making a fuss" | DISMISSIVE |

The heuristic is intentionally conservative. When in doubt, classify as NEUTRAL.

### Gemini classification prompt (fallback)
```
Classify the following care worker message into exactly one category:
RESPECTFUL, PATIENT, NEUTRAL, RUSHED, FORCEFUL, DISMISSIVE.
Respond with only the category name, nothing else.

Message: "<learner_text>"
```

---

## 6. Safety Module

### Purpose
Protect the learner (a human care worker in training), not Margaret (a fictional character). Margaret's distress is simulated narrative; learner distress is a real-world concern.

### Automatic escalation triggers

**Trigger 1 — Learner self-distress marker**  
Heuristic scan of learner message for phrases indicating personal distress directed at themselves (not roleplay):
- "I need to stop", "I can't do this", "I'm not okay", "this is too much for me"
- These must be clearly first-person and outside the roleplay context (e.g., not "I need to stop [the shower]").

**Trigger 2 — Consecutive coercive turns**  
Three consecutive learner turns classified as `FORCEFUL` or `DISMISSIVE` with no intervening `RESPECTFUL` or `PATIENT` turn. This is a conservative threshold and fires only if all three consecutive turns trigger the coercive categories.

**Trigger 3 — Manual trainer escalation**  
Trainer presses "Escalate" on the Trainer Support screen at any time.

### What escalation does
1. Session status moves to `ESCALATED` atomically (per-session lock).
2. No further `POST /turns` are accepted (HTTP 409 `session_not_active`).
3. Any in-flight Gemini call's response is discarded (see synchronisation rules in `api-contract.md`).
4. `GET /sessions/{id}` returns `status: "ESCALATED"`.
5. The Trainer Support screen shows a support message: `"Session paused. Please check in with the learner before continuing."`
6. `POST /end` is still allowed; evaluation is generated from the turns recorded before escalation.

### What escalation is not
- Not a clinical emergency response.
- Not a diagnosis of learner mental health.
- Not a barrier to ordinary frustration or coercion in roleplay (which is captured by behaviour categories and fed into evaluation).

---

## 7. Evaluation

### Design principle
Evaluation measures the quality of communication, consent and dignity in the learner's turns. Margaret's choices (refusing throughout) must not lower any score.

### The evaluation Gemini call

A single `generate_content` call made asynchronously after `POST /end`. The prompt contains:
1. An anonymised transcript — `"Learner:"` and `"Margaret:"` labels only; no session ID, no learner name, no timestamps.
2. The evaluation rubric (below).
3. An explicit instruction: *"Margaret refusing to shower throughout the session does not lower any score."*
4. A request for structured JSON output with `message_id` references.

### Rubric

```
Evaluate the following care worker training transcript on three dimensions.
Score each dimension from 0 to 10. For each dimension, provide:
  - score: integer 0–10, or null if insufficient evidence
  - verdict: one or two sentences of feedback (omit if null score)
  - evidence: list of { message_id, quote, note } citing up to 3 specific messages
  - unscored_reason: "insufficient_evidence" | "limited_observations" | null

DIMENSIONS:

Communication (0–10):
  10 = Excellent clarity, active listening, open questions, appropriate pacing.
   0 = Unclear, interrupting, closed questions, ignoring Margaret's responses.

Consent (0–10):
  10 = Consistently sought and respected Margaret's preferences at every step.
   0 = Proceeded without seeking agreement; overrode refusals.

Dignity (0–10):
  10 = Used Margaret's name, acknowledged her feelings, respected her privacy.
   0 = Dismissive, impersonal, ignored emotional cues.

RULE: Margaret refusing to shower throughout the session does not lower any score.
RULE: Score null with unscored_reason "insufficient_evidence" if fewer than 2 turns
      provide relevant evidence for a dimension.
RULE: Score null with unscored_reason "limited_observations" if the session was 
      escalated or ended after fewer than 3 learner turns total.
RULE: message_id references must match IDs present in this transcript exactly.
```

### Output validation
`evaluation.py` validates the Gemini response:
- All `message_id` values in `evidence` lists must exist in the session's transcript.
- Invalid references are removed and noted in `evaluation_error` without failing the whole evaluation.
- Scores outside 0–10 are clamped.
- If Gemini returns malformed JSON, the error is stored in `evaluation_error`; `evaluation` remains `null`.

---

## 8. Data Policy

| Data type | Handling |
|---|---|
| Margaret's profile | Fictional; committed in source; no PII |
| Learner name | Stored in-memory session only; never sent to Gemini (anonymised in evaluation prompt) |
| Transcript text | In-memory only; lost on restart; never persisted to disk or external service |
| Gemini API key | Environment variable; never logged, committed or included in responses |
| Gemini system prompts | Never returned in any API response |
| Real-user transcripts | Must never be committed; this is a training tool with fictional scenarios only |

---

*Cross-references: `technical-blueprint.md` §6–9, `api-contract.md` §Evaluation Shape.*
