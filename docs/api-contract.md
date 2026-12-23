# MARGARET — REST API Contract

> Phase 00 document. All endpoints are planned; none are implemented yet.  
> Base path: `/api/v1`  
> Content-Type: `application/json` for all request and response bodies.  
> All timestamps: ISO 8601 UTC, e.g. `2026-12-23T14:30:00.000Z`.  
> All IDs: opaque UUID v4 strings.

---

## Conventions

### Request ID
Every request should include the header `X-Request-ID: <uuid>`. The backend echoes it in the response as `X-Request-ID`. If omitted, the backend generates one. This enables client-side correlation and idempotent retry logging.

### Versioning
The URL prefix `/api/v1` is the API version. Breaking changes will use `/api/v2`. Non-breaking additions (new optional fields, new enum values in non-exhaustive sets) are made in-place with a changelog note.

### Typed error shape
All errors use this envelope:

```json
{
  "error": {
    "code": "session_not_found",
    "message": "No session with id '...' exists.",
    "request_id": "req_abc123"
  }
}
```

| Field | Type | Description |
|---|---|---|
| `code` | string | Machine-readable error code (see per-endpoint tables) |
| `message` | string | Human-readable description; safe to display in a UI |
| `request_id` | string | Echoes the request's `X-Request-ID` |

### Bounded lengths and capacity

| Limit | Value | Rationale |
|---|---|---|
| Learner turn text | ≤ 2 000 characters | Prevents prompt-injection overloads |
| `client_turn_id` | ≤ 64 characters | UUID v4 is 36 chars; headroom for other formats |
| Session history cap | 20 turns (verbatim) | Fits comfortably in `gemini-3.8-flash` context |
| Structured facts | 20 key-value pairs | Bounded system-prompt injection size |
| Concurrent sessions per process | 100 (soft; in-memory dict) | Prototype limit; documented |
| Session idle expiry | 2 hours after last activity | In-memory cleanup; prevents unbounded growth |
| Evaluation text quote length | ≤ 500 characters per quote | Keeps feedback concise |

### Idempotency and retry semantics

A client may retry a request with the same `X-Request-ID` if it receives a network error or 5xx. The backend deduplicates by `(session_id, client_turn_id)` for turns. For session creation there is no deduplication — each call creates a new session.

| Scenario | Behaviour |
|---|---|
| Same `client_turn_id` replayed on same session | Returns 200 with the original response (idempotent replay) |
| Same `client_turn_id` replayed while first is still in-flight | Returns 409 with `turn_in_progress` |
| Different `client_turn_id` while another turn is in-flight | Returns 409 with `concurrent_turn_conflict`; client should retry after the first completes |
| Payload mismatch on replay (same id, different text) | Returns 409 with `turn_id_conflict` |

---

## Session Lifecycle

```
                   POST /sessions
                        │
                        ▼
                     ACTIVE  ◄──── POST /turns (stays ACTIVE)
                    /      \
                   /        \
  POST /escalate  /          \  POST /end
                 ▼            ▼
            ESCALATED      COMPLETED
                 \
                  \ POST /end
                   ▼
               COMPLETED  (terminal)
```

**CREATED is an internal transient state.** The `POST /sessions` response always returns `status: "ACTIVE"` and includes Margaret's scripted opening message. CREATED is never visible in any API response.

| Transition | Allowed? | Notes |
|---|---|---|
| ACTIVE → ACTIVE | ✓ | Each turn stays ACTIVE |
| ACTIVE → ESCALATED | ✓ | Via `POST /escalate` |
| ACTIVE → COMPLETED | ✓ | Via `POST /end` |
| ESCALATED → COMPLETED | ✓ | Via `POST /end` |
| ESCALATED → ACTIVE | ✗ | Cannot resume after escalation |
| COMPLETED → anything | ✗ | Terminal; `POST /end` on COMPLETED is idempotent 200 |

---

## Endpoints

---

### `GET /api/v1/health`

Health check for the process and its dependencies.

**Request:** No body, no path params.

**Response 200:**
```json
{
  "status": "ok",
  "version": "0.1.0",
  "timestamp": "2026-12-23T14:30:00.000Z"
}
```

**Response 503** (provider unreachable on startup probe):
```json
{
  "status": "degraded",
  "reason": "provider_unavailable",
  "timestamp": "2026-12-23T14:30:00.000Z"
}
```

**Notes:** The health endpoint does not create sessions or call the provider per-request. It may optionally perform a lightweight provider ping at application startup and cache the result.

---

### `POST /api/v1/sessions`

Create a new session. Transitions internally through CREATED to ACTIVE immediately. Returns the initial Margaret greeting.

**Request body:**
```json
{
  "learner_name": "Alex",
  "trainer_mode": true
}
```

| Field | Type | Required | Constraints |
|---|---|---|---|
| `learner_name` | string | No | ≤ 100 chars; defaults to `"Learner"` |
| `trainer_mode` | boolean | No | Defaults to `false`; enables trainer screen data in responses |

**Response 201:**
```json
{
  "session_id": "sess_a1b2c3d4-...",
  "status": "ACTIVE",
  "trainer_mode": true,
  "created_at": "2026-12-23T14:30:00.000Z",
  "opening_message": {
    "message_id": "msg_e5f6a7b8-...",
    "role": "margaret",
    "text": "Oh — hello, dear. I wasn't expecting anyone just now.",
    "timestamp": "2026-12-23T14:30:00.000Z"
  }
}
```

| Field | Type | Notes |
|---|---|---|
| `session_id` | string | Opaque UUID; use in all subsequent requests |
| `status` | `"ACTIVE"` | Always ACTIVE on creation |
| `trainer_mode` | boolean | Echoed from request |
| `created_at` | string | UTC ISO 8601 |
| `opening_message` | object | Margaret's scripted first line; stable across model calls |

**Error codes:**

| HTTP | `code` | Condition |
|---|---|---|
| 422 | `validation_error` | `learner_name` too long |
| 429 | `capacity_exceeded` | In-memory session cap reached; retry later |
| 503 | `provider_unavailable` | Session initialisation failed at the provider boundary |

---

### `GET /api/v1/sessions/{session_id}`

Retrieve current session state. This is the authoritative resume point; the frontend should call this after any page reload.

**Path params:** `session_id` (string, required)

**Response 200:**
```json
{
  "session_id": "sess_a1b2c3d4-...",
  "status": "ACTIVE",
  "trainer_mode": true,
  "created_at": "2026-12-23T14:30:00.000Z",
  "last_activity_at": "2026-12-23T14:35:12.000Z",
  "turn_count": 4,
  "behaviour_summary": {
    "current": "RESPECTFUL",
    "distribution": {
      "RESPECTFUL": 2,
      "NEUTRAL": 1,
      "RUSHED": 1
    }
  },
  "evaluation": null,
  "transcript": [
    {
      "message_id": "msg_e5f6a7b8-...",
      "role": "margaret",
      "text": "Oh — hello, dear. I wasn't expecting anyone just now.",
      "timestamp": "2026-12-23T14:30:00.000Z",
      "behaviour": null
    },
    {
      "message_id": "msg_f9a0b1c2-...",
      "role": "learner",
      "text": "Good morning Margaret, my name is Alex.",
      "timestamp": "2026-12-23T14:30:45.000Z",
      "behaviour": "RESPECTFUL"
    }
  ]
}
```

**Trainer-only fields** (included only when `trainer_mode: true`):
```json
{
  "trainer_hints": {
    "margaret_state": "GUARDED",
    "distress_flag": false,
    "escalation_recommended": false,
    "coaching_note": "Good start — Margaret seems open."
  }
}
```

**Notes:**
- `evaluation` is `null` until the session is `COMPLETED` and evaluation has finished. It is an object (see §Evaluation shape) or `null`.
- `behaviour` on the opening `margaret` message is always `null` (behaviour tracks learner turns only).
- `transcript` is the full verbatim history (up to 20 turns); older turns that have been summarised are omitted from `transcript` but their content is included in `compact_summary` (not exposed in this endpoint — internal only).

**Error codes:**

| HTTP | `code` | Condition |
|---|---|---|
| 404 | `session_not_found` | Unknown `session_id` |

---

### `POST /api/v1/sessions/{session_id}/turns`

Submit a learner turn and receive Margaret's response.

**Path params:** `session_id` (string, required)

**Request body:**
```json
{
  "client_turn_id": "clt_12345678-...",
  "text": "Good morning Margaret, would you like to freshen up today?"
}
```

| Field | Type | Required | Constraints |
|---|---|---|---|
| `client_turn_id` | string | **Yes** | ≤ 64 chars; must be unique per session; used for idempotency |
| `text` | string | **Yes** | 1–2 000 chars; trimmed whitespace |

**Response 200:**
```json
{
  "turn_id": "turn_9d8e7f6a-...",
  "client_turn_id": "clt_12345678-...",
  "learner_message": {
    "message_id": "msg_a1b2c3d4-...",
    "role": "learner",
    "text": "Good morning Margaret, would you like to freshen up today?",
    "timestamp": "2026-12-23T14:31:00.000Z",
    "behaviour": "RESPECTFUL"
  },
  "margaret_message": {
    "message_id": "msg_b5c6d7e8-...",
    "role": "margaret",
    "text": "Oh... I had a wash yesterday, didn't I? I'm quite alright, thank you.",
    "timestamp": "2026-12-23T14:31:03.000Z",
    "behaviour": null
  },
  "session_status": "ACTIVE",
  "trainer_hints": null
}
```

**Trainer hints** (when `trainer_mode: true`):
```json
{
  "trainer_hints": {
    "margaret_state": "RESISTANT",
    "distress_flag": false,
    "escalation_recommended": false,
    "coaching_note": "Margaret expressed mild resistance. Continue at her pace."
  }
}
```

**Idempotent replay** (same `client_turn_id`):  
Returns HTTP 200 with the original response object unchanged. The backend does not call Gemini again.

**Error codes:**

| HTTP | `code` | Condition |
|---|---|---|
| 404 | `session_not_found` | Unknown `session_id` |
| 409 | `session_not_active` | Session is ESCALATED or COMPLETED; also returned when a manual escalate/end won the race against an in-flight turn — the late provider response is discarded and nothing is appended |
| 409 | `turn_in_progress` | Same `client_turn_id` is still being processed |
| 409 | `concurrent_turn_conflict` | A different turn is in-flight; retry after it completes |
| 409 | `turn_id_conflict` | Same `client_turn_id` with different `text` payload |
| 422 | `validation_error` | Text empty, too long, malformed JSON body, or `client_turn_id` missing/too long |
| 503 | `provider_unavailable` | The conversation provider failed. Retrying with the SAME `client_turn_id` is safe and starts a fresh logical attempt |

**Provider-failure retry semantics.** A failed turn is never cached as a
result. On `provider_unavailable` the server releases the turn reservation, so
a retry with the same `client_turn_id` (and the same text) re-invokes the
provider and, on success, commits exactly one transcript pair. Replays of a
turn that already committed return the cached result without any provider
call. A `turn_id_conflict` remains reserved for the same-id-different-text
case only.

**Terminal races.** Escalate and end acquire the per-session lock, set state
and release any in-flight reservation token immediately; they never wait for a
provider response. A turn that returns after that point fails a state and
reservation-token recheck before any write, its response is discarded, and the
client receives `409 session_not_active` with the authoritative status
available from `GET /sessions/{id}`. Committed replay results stay cached, so
idempotent replays still work after a session ends.

---

### `POST /api/v1/sessions/{session_id}/escalate`

Escalate a session. Moves status from ACTIVE → ESCALATED. Idempotent: calling on an already-ESCALATED session returns 200 unchanged.

**Path params:** `session_id` (string, required)

**Request body:**
```json
{
  "reason": "Learner appears distressed"
}
```

| Field | Type | Required | Constraints |
|---|---|---|---|
| `reason` | string | No | ≤ 500 chars; recorded for trainer context |

**Response 200:**
```json
{
  "session_id": "sess_a1b2c3d4-...",
  "status": "ESCALATED",
  "escalated_at": "2026-12-23T14:40:00.000Z",
  "reason": "Learner appears distressed",
  "support_message": "Session paused. Please check in with the learner before continuing."
}
```

**In-flight turn interaction:**  
If a turn is in-flight when escalate arrives, the turn's response is discarded on return. The state check after the Gemini provider call will find `ESCALATED` and prevent appending or speaking the response. The escalate endpoint returns immediately with the new status; it does not wait for the in-flight turn to settle.

**Error codes:**

| HTTP | `code` | Condition |
|---|---|---|
| 404 | `session_not_found` | Unknown `session_id` |
| 409 | `session_already_completed` | Session is COMPLETED; cannot escalate |

---

### `POST /api/v1/sessions/{session_id}/end`

End a session and trigger evaluation. Moves status to COMPLETED. Idempotent: calling on an already-COMPLETED session returns 200 with the existing final state (no re-evaluation).

**Path params:** `session_id` (string, required)

**Request body:** Empty `{}` or omit body.

**Response 200:**
```json
{
  "session_id": "sess_a1b2c3d4-...",
  "status": "COMPLETED",
  "ended_at": "2026-12-23T14:50:00.000Z",
  "turn_count": 8,
  "evaluation_pending": true
}
```

`evaluation_pending: true` means evaluation has been triggered asynchronously. The client should poll `GET /sessions/{id}` until `evaluation` is non-null, or display a spinner.

**Idempotent second call** (session already COMPLETED):
```json
{
  "session_id": "sess_a1b2c3d4-...",
  "status": "COMPLETED",
  "ended_at": "2026-12-23T14:50:00.000Z",
  "turn_count": 8,
  "evaluation_pending": false
}
```

**Failed evaluation** (Gemini call errored):  
Session is still COMPLETED. `GET /sessions/{id}` returns:
```json
{
  "evaluation": null,
  "evaluation_error": "Evaluation generation failed: upstream timeout"
}
```

**Error codes:**

| HTTP | `code` | Condition |
|---|---|---|
| 404 | `session_not_found` | Unknown `session_id` |

---

## Evaluation Shape (returned in `GET /sessions/{id}`)

```json
{
  "evaluation": {
    "generated_at": "2026-12-23T14:50:08.000Z",
    "session_escalated": false,
    "total_learner_turns": 8,
    "dimensions": {
      "communication": {
        "score": 7,
        "max": 10,
        "verdict": "You used open questions and gave Margaret time to respond. Consider reflecting her feelings more explicitly.",
        "evidence": [
          {
            "message_id": "msg_a1b2c3d4-...",
            "quote": "Good morning Margaret, would you like to freshen up today?",
            "note": "Open question, respectful tone."
          }
        ]
      },
      "consent": {
        "score": 8,
        "max": 10,
        "verdict": "You consistently sought Margaret's agreement and did not proceed when she declined.",
        "evidence": [...]
      },
      "dignity": {
        "score": 6,
        "max": 10,
        "verdict": "Margaret was addressed by name. Some phrases could acknowledge her feelings more warmly.",
        "evidence": [...]
      }
    },
    "overall_note": "Margaret declined throughout the session. This is a valid outcome — the goal is respectful communication, not compliance.",
    "behaviour_distribution": {
      "RESPECTFUL": 5,
      "NEUTRAL": 2,
      "RUSHED": 1
    }
  }
}
```

**Unscored dimension example** (insufficient evidence):
```json
{
  "communication": {
    "score": null,
    "max": 10,
    "verdict": null,
    "evidence": [],
    "unscored_reason": "insufficient_evidence",
    "turn_count_seen": 1
  }
}
```

**Limited observations** (session ended early or was escalated):
```json
{
  "communication": {
    "score": null,
    "max": 10,
    "verdict": "Session was escalated after 2 turns; too few turns to score reliably.",
    "evidence": [],
    "unscored_reason": "limited_observations",
    "turn_count_seen": 2
  }
}
```

---

## Sequence Diagrams

### Session creation and first turn

```
Browser                    FastAPI                   Gemini
  │                           │                         │
  │  POST /sessions            │                         │
  │ ──────────────────────────►│                         │
  │                           │  (scripted greeting,    │
  │                           │   no Gemini call)       │
  │  201 { session_id,        │                         │
  │        opening_message }  │                         │
  │◄──────────────────────────│                         │
  │                           │                         │
  │  POST /turns               │                         │
  │  { client_turn_id, text } │                         │
  │ ──────────────────────────►│                         │
  │                           │ reserve turn slot       │
  │                           │ check session ACTIVE    │
  │                           │  generateContent(       │
  │                           │    system_prompt,       │
  │                           │    history, text)       │
  │                           │ ───────────────────────►│
  │                           │                         │
  │                           │◄─── Margaret response ──│
  │                           │ check session still     │
  │                           │  ACTIVE (not escalated) │
  │                           │ append both messages    │
  │                           │ update behaviour        │
  │  200 { learner_message,   │                         │
  │        margaret_message } │                         │
  │◄──────────────────────────│                         │
```

### Manual escalation during in-flight turn

```
Browser                    FastAPI                   Gemini
  │                           │                         │
  │  POST /turns  (turn A)    │                         │
  │ ──────────────────────────►│                         │
  │                           │  generateContent() ────►│
  │                           │  (awaiting...)          │
  │                           │                         │
  │  POST /escalate           │                         │
  │ ──────────────────────────►│                         │
  │                           │  set status=ESCALATED   │
  │  200 { ESCALATED }        │  (no wait for turn A)   │
  │◄──────────────────────────│                         │
  │                           │                         │
  │                           │◄─── Margaret response ──│
  │                           │  check: status=ESCALATED│
  │                           │  discard response       │
  │                           │  (not appended, not     │
  │                           │   spoken, turn slot     │
  │                           │   released)             │
```

### Session end with evaluation

```
Browser                    FastAPI                   Gemini
  │                           │                         │
  │  POST /end                │                         │
  │ ──────────────────────────►│                         │
  │  200 { evaluation_pending:│                         │
  │         true }            │                         │
  │◄──────────────────────────│                         │
  │                           │  (async task)           │
  │                           │  generateContent(       │
  │                           │    evaluation_prompt,   │
  │                           │    transcript) ────────►│
  │                           │◄─────────────────────── │
  │                           │  store evaluation       │
  │                           │                         │
  │  GET /sessions/{id}       │                         │
  │ ──────────────────────────►│                         │
  │  200 { evaluation: {...} }│                         │
  │◄──────────────────────────│                         │
```

---

## Synchronisation Rules

### Turn reservation
Before calling Gemini for a turn, the service atomically writes a `pending` marker into the session under a per-session `asyncio.Lock`. No global lock is held during the Gemini call.

### Deduplication
The session stores a dict `{client_turn_id → TurnResult}`. On receiving a turn:
1. Acquire per-session lock.
2. Check `client_turn_id` exists → return cached result (200, idempotent).
3. Check `client_turn_id` is `pending` → return 409 `turn_in_progress`.
4. Check another turn is `pending` → return 409 `concurrent_turn_conflict`.
5. Write `client_turn_id → pending`. Release lock.
6. Call Gemini (no lock held).
7. Acquire lock. Check session status.
   - If ESCALATED or COMPLETED: discard result, release lock, return 409.
   - Otherwise: append messages, write `client_turn_id → result`, release lock.

### Escalation / end priority
Escalate and end acquire the per-session lock and set state immediately. They do not wait for in-flight Gemini calls. The in-flight turn will find the new state at step 7 above and discard its output.

### Evaluation on repeated end
If `POST /end` is called on a COMPLETED session, it returns 200 idempotently with the existing state. `evaluation_pending: false`. No second Gemini evaluation call is made.

---

*See `technical-blueprint.md` for domain model details, character memory and behaviour categories.*
