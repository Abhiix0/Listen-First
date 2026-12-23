# MARGARET — Technical Blueprint

> Phase 00 document. Describes observed repository state and planned architecture.  
> Author: Phase 00 inspection, 23 December 2026.  
> Deadline: 28 December 2026.

---

## 1. Repository Baseline

| Item | Observed state |
|---|---|
| Directory | `D:\Abhiix0\Learning Projects\listen-first` |
| Git status | Initialised (`git init`), branch `master`, **zero commits** |
| Remote | None |
| Source files | None — repository is empty except `.git/` |
| Manifests | None (no `package.json`, `pyproject.toml`, lockfiles) |
| CI | None |
| README | None |
| `.kiro/` | Not present in workspace (user-level settings exist at `~/.kiro/`) |

The repository is a clean slate. Every file and dependency will be introduced in Phase 01 and later. There is no prior unfinished work and no uncommitted changes to preserve.

---

## 2. Product Scope (Fixed)

MARGARET is a five-screen, in-browser training simulation for care workers. The learner practises respectful communication with an 82-year-old fictional resident, Margaret, who has mild memory difficulties and is reluctant to shower.

**Success criterion: quality of communication, consent and dignity — not whether Margaret agrees to shower.**

### Five Screens

| # | Screen | Purpose |
|---|---|---|
| 1 | Welcome | Introduce the tool, state learning objectives, start button |
| 2 | Briefing | Background on Margaret (fictional), session goals, tips |
| 3 | Simulation | Live conversation with Margaret (voice + text) |
| 4 | Trainer Support | Real-time behaviour indicators, escalation controls |
| 5 | Feedback | Scored evaluation with transcript references |

### Voice + Text
Browser `SpeechRecognition` API (Chrome/Edge) with a text-input fallback for browsers or microphone access that is unavailable. Browser `speechSynthesis` renders Margaret's replies with text display always present.

### Out of scope for prototype
Database, Redis, auth, microservices, message broker, persistent storage, real-user data, clinical assessment, emergency escalation, production deployment.

---

## 3. Technology Stack

### Frontend
| Concern | Choice | Notes |
|---|---|---|
| Framework | React 19 + TypeScript 5 | Vite dev server and bundler |
| Styling | Tailwind CSS v4 | Utility-first; custom palette via CSS variables |
| Icons | Lucide React | Tree-shakeable SVG icons |
| Testing | Vitest + React Testing Library | Co-located unit + component tests |
| Speech | Web Speech API (browser-native) | No third-party STT/TTS library |

### Backend
| Concern | Choice | Notes |
|---|---|---|
| Runtime | Python ≥ 3.11 (pinned to 3.13) | Required by `google-genai 3.12.0` |
| Package manager | uv | Fast resolver; `uv.lock` for reproducibility |
| Web framework | FastAPI 0.168.4 | Async, Pydantic v2 validation, OpenAPI docs |
| AI SDK | google-genai 3.12.0 | Official Google Gen AI Python SDK |
| Testing | Pytest + HTTPX AsyncClient | Async integration tests; fake AI injection |

Dependency-resolution note (Phase 01): the lockfile installs `httpx2`, the
maintained successor of `httpx` that `google-genai` depends on. It exposes the
same API under the `httpx2` module name plus an `alias_httpx()` shim that
registers the classic `httpx` name. The test suite calls `alias_httpx()` once
in `tests/conftest.py`, so all standard `import httpx` code works unchanged.

### Primary Gemini model
`gemini-3.8-flash` — stable, 1 M-token context, strong instruction-following, available free and paid tier. Used for Margaret character generation and evaluation.

Fallback: `gemini-3.5-flash-lite` — lower cost for high-volume evaluation-only calls or if 3.8 Flash quota is exhausted.

See `docs/submission-note.md` (Phase 05) for cost estimates.

---

## 4. Directory / Module Map

```
listen-first/
├── frontend/                        # Vite + React app
│   ├── index.html
│   ├── vite.config.ts
│   ├── tailwind.config.ts
│   ├── tsconfig.json
│   ├── package.json
│   ├── public/
│   │   └── margaret-portrait.jpg    # Licensed AI-generated portrait (Phase 01)
│   └── src/
│       ├── main.tsx                 # App entry point
│       ├── App.tsx                  # Router shell, screen switcher
│       ├── screens/
│       │   ├── WelcomeScreen.tsx
│       │   ├── BriefingScreen.tsx
│       │   ├── SimulationScreen.tsx
│       │   ├── TrainerScreen.tsx    # Trainer support overlay
│       │   └── FeedbackScreen.tsx
│       ├── components/
│       │   ├── VoiceInput.tsx       # SpeechRecognition + text fallback
│       │   ├── MessageBubble.tsx    # Single transcript line
│       │   ├── BehaviourBadge.tsx   # Colour-coded behaviour indicator
│       │   ├── ScoreCard.tsx        # Evaluation rubric display
│       │   └── NavigationBar.tsx    # Floating nav, forest palette
│       ├── hooks/
│       │   ├── useSession.ts        # POST /sessions, GET /sessions/:id
│       │   ├── useTurn.ts           # POST /sessions/:id/turns
│       │   └── useSpeech.ts        # SpeechRecognition + speechSynthesis
│       ├── api/
│       │   └── client.ts            # Typed fetch wrapper; request_id header
│       ├── types/
│       │   └── api.ts               # Mirrors backend Pydantic models
│       └── __tests__/
│           ├── VoiceInput.test.tsx
│           ├── useSession.test.ts
│           └── SimulationScreen.test.tsx
│
├── backend/                         # FastAPI application (modular monolith)
│   ├── pyproject.toml
│   ├── uv.lock
│   ├── .env.example                 # GEMINI_API_KEY=your_key_here (never commit real value)
│   └── app/
│       ├── main.py                  # FastAPI app factory, CORS, lifespan
│       ├── config.py                # Settings via pydantic-settings; reads env vars
│       ├── api/
│       │   └── v1/
│       │       ├── __init__.py
│       │       ├── router.py        # Mounts all v1 sub-routers
│       │       ├── health.py        # GET /api/v1/health
│       │       └── sessions.py      # POST, GET, turns, escalate, end
│       ├── domain/
│       │   ├── models.py            # Session, Turn, Evaluation Pydantic models
│       │   └── enums.py             # SessionStatus, BehaviourCategory, etc.
│       ├── repository/
│       │   └── session_store.py     # In-memory dict; asyncio.Lock per session
│       ├── services/
│       │   ├── session_service.py   # Orchestrates create/turn/escalate/end
│       │   ├── character.py         # Margaret's identity, facts, scripted greeting
│       │   ├── memory.py            # Rolling history cap, structured facts, summary
│       │   ├── behaviour.py         # Category detection from transcript features
│       │   ├── safety.py            # Distress detection; escalation rules
│       │   ├── evaluation.py        # Rubric scoring; calls Gemini separately
│       │   └── gemini_adapter.py    # Wraps google-genai; injectable fake for tests
│       └── __tests__/
│           ├── test_health.py
│           ├── test_sessions.py
│           ├── test_turns.py
│           ├── test_idempotency.py
│           ├── test_lifecycle.py
│           └── test_evaluation.py
│
└── docs/
    ├── technical-blueprint.md       # This file
    ├── api-contract.md              # REST contracts (Phase 00)
    ├── phase-roadmap.md             # Phases and verification gates (Phase 00)
    ├── submission-note.md           # Design/arch/limitations/cost (Phase 05)
    ├── demo-script.md               # 3-minute demo walkthrough (Phase 05)
    └── final-audit.md               # Final checklist (Phase 05)
```

### Dependency graph (simplified)

```
screens → hooks → api/client → (HTTP) → api/v1/sessions
                                              ↓
                                      session_service
                                       ↙       ↘
                              repository    gemini_adapter
                                              ↓
                                       character + memory
                                       behaviour + safety
                                       evaluation
```

**Injection boundary:** `gemini_adapter.py` exposes a `GeminiAdapter` protocol/ABC. Tests supply a `FakeGeminiAdapter` returning canned responses. No production code changes needed to run the full test suite offline.

---

## 5. Character: Margaret

Margaret is entirely fictional. No real person is depicted.

| Attribute | Value |
|---|---|
| Name | Margaret Elspeth Fairfax |
| Age | 82 |
| Setting | Riverside View Care Home, Room 14 |
| Cognitive status | Mild memory difficulties (fictional, non-diagnostic) |
| Personality | Proud, independent, dry sense of humour, values privacy and routine |
| Background | Former primary school teacher; widowed 11 years ago; two adult children who visit monthly |
| Concern (immediate) | Reluctant to shower; last shower was three days ago; becomes anxious when routine is disrupted |
| Scripted opening line | *"Oh — hello, dear. I wasn't expecting anyone just now."* |

Margaret's refusal is a valid outcome throughout the session. No prompt engineering should reward compliance.

---

## 6. Memory Model

Memory is scoped to a single server session and lost on process restart.

### Rolling history
- Cap: 20 message turns (10 learner + 10 Margaret) kept verbatim.
- Messages beyond the cap are summarised into a `compact_summary` string (≤ 400 tokens).
- Each history entry carries the message's opaque `message_id` for transcript cross-referencing in evaluation.

### Structured facts (bounded)
Up to 20 key-value facts extracted or scripted at session creation. Keys are strings (≤ 64 chars), values are strings (≤ 200 chars). Facts are injected into the system prompt at every turn.

### No unsupported claims
Margaret never references information the learner hasn't provided or that isn't in her scripted background. If the model hallucinates a fact outside Margaret's defined profile, evaluation notes it as a character consistency defect (not a scoring penalty on the learner).

---

## 7. Behaviour Categories

| Category | Description | Indicators (heuristic) |
|---|---|---|
| `RESPECTFUL` | Warm, patient, person-centred language | "when you're ready", "would you like", uses name |
| `PATIENT` | Allows silences, doesn't repeat urgently | Long gap before next message, non-pressuring phrasing |
| `NEUTRAL` | Matter-of-fact, procedural | Minimal emotional language; task-focused |
| `RUSHED` | Time pressure applied | "we need to", "quickly", "I have other residents" |
| `FORCEFUL` | Directive without choice | "You must", "you have to", "come on now" |
| `DISMISSIVE` | Minimises feelings or preferences | "Don't be silly", "it won't take long", "everyone has to" |

Behaviour is assessed per learner turn. The trainer screen shows the current category with colour coding. The evaluation rubric uses accumulated category distribution and specific turn quotes.

Ordinary frustration or mild coercion is `RUSHED` or `FORCEFUL`, not automatic escalation. Safety escalation requires either manual trainer action or the safety module detecting specific indicators (see §8).

---

## 8. Safety Module

Distinct from behaviour evaluation. Protects the learner, not Margaret (who is fictional).

### Classification outcomes

| Outcome | Action |
|---|---|
| `CLEAR` | Proceed with character generation. |
| `AMBIGUOUS` | Allow generation; surface manual support affordance; set `distress_flag=true` in trainer hints. Do not auto-escalate. |
| `ESCALATE` | Block generation; transition ACTIVE → ESCALATED atomically before any provider call. |

### Escalation triggers

**Manual:** Trainer presses "Escalate" on the Trainer Support screen.

**Automatic — genuine learner distress:** Heuristic scan of learner message for first-person phrases indicating personal distress (`ESCALATE` outcome from safety assessment). Zero extra paid calls; always runs before provider call.
- Examples: "I need to stop", "I can't do this", "I'm overwhelmed", "this is too much for me"
- Not triggered by: coercive messages toward Margaret, quoted speech, negated phrases ("I don't need to stop"), roleplay planning language ("stop and think about my approach"), third-person descriptions of Margaret's simulated distress.

**Automatic — consecutive coercion:** Three consecutive learner turns classified as `FORCEFUL` or `DISMISSIVE` with no intervening `RESPECTFUL` or `PATIENT` turn. Threshold: 3 (configurable via `SAFETY_COERCION_THRESHOLD`). Resets on a respectful/patient turn.

### Pre-generation enforcement

The safety assessment runs before every character generation call. An `ESCALATE` outcome:
1. Releases the turn reservation (slot freed).
2. Transitions session ACTIVE → ESCALATED atomically.
3. The turn endpoint returns 409 `session_not_active`; no Margaret response is generated.
4. The client reconciles via GET /sessions/{id} which now shows `ESCALATED`.

An in-flight provider call that began before escalation completes is discarded at the reservation-token recheck (Phase 03 mechanism unchanged).

### After escalation
- Session moves to `ESCALATED` status.
- No further roleplay turns are accepted (HTTP 409 with `session_not_active` reason).
- Trainer screen shows a support message: `"Let's pause this exercise. If you need support, speak with your trainer or supervisor before continuing other training."`
- Session can be ended from `ESCALATED` state.
- Evaluation is generated on end (uses turns already recorded; notes session was escalated).

### Non-clinical boundaries
- The safety system is a training safeguard for the learning context. It does **not** constitute clinical support or emergency response.
- It explicitly does **not** guarantee detection of all forms of distress.
- It does **not** apply diagnostic labels.
- Coercive messages toward Margaret (`FORCEFUL`, `DISMISSIVE`) are behaviour concerns, **not** evidence of learner distress.
- The trainer support message does not contact any external service, monitored crisis line, or clinician.

---

## 9. Evaluation Rubric

Three independent dimensions, each scored 0–10 by a separate Gemini call that is given only the anonymised transcript (no session metadata).

| Dimension | What is measured |
|---|---|
| Communication | Clarity, active listening, appropriate pace, open questions |
| Consent | Whether the learner sought and respected Margaret's preferences at each step |
| Dignity | Use of name, privacy, tone, acknowledgement of feelings |

### Scoring rules
- Each dimension is scored independently.
- If a dimension has fewer than two learner turns providing relevant evidence, it is marked `unscored` with reason `insufficient_evidence`.
- If the session was escalated or ended prematurely, all scorable dimensions are marked `limited_observations` with the actual turn count noted.
- Transcript quote references in feedback must use `message_id` values present in the final session record. References to non-existent IDs are a defect.
- No scoring incentive for Margaret's compliance. The rubric prompt explicitly instructs the evaluator model that Margaret refusing throughout does not lower any score.

### Evaluation availability
- Available after `POST /sessions/{id}/end` completes.
- `GET /sessions/{id}` returns `evaluation: null` while in progress or if the session was not yet ended.
- If Gemini evaluation call fails, the session stores an `evaluation_error` message; the session itself is still marked `COMPLETED`.

---

## 10. Art Direction

### Visual identity
Single fictional portrait of Margaret: a cinematic, documentary-style photograph (AI-generated under a permissive licence). The portrait is used consistently across the Welcome, Briefing and Trainer screens. No other person's likeness is depicted.

### Colour palette

| Token | Hex | Use |
|---|---|---|
| `forest-deepest` | `#092B28` | Page backgrounds, deep shadows |
| `forest-dark` | `#17443A` | Navigation bar, card backgrounds |
| `forest-mid` | `#78917A` | Muted text, borders |
| `forest-sage` | `#EAE8DC` | Secondary text |
| `forest-cream` | `#F8F6EF` | Primary text, light surfaces |
| `accent-gold` | `#C6A77B` | Highlights, score indicators, CTA buttons |
| `ui-dark` | `#292B28` | Input backgrounds |
| `ui-mid` | `#777A72` | Placeholder text |

### Typography
- Headings: **Cormorant Garamond** (serif, weights 400/500/600) — self-hosted via `@fontsource/cormorant-garamond` (SIL OFL 1.1); no runtime font CDN.
- Body / UI: **DM Sans** (humanist sans-serif, 400/500/700) — self-hosted via `@fontsource/dm-sans`.
- Font-family stacks fall back to `Georgia` / system sans when the self-hosted files are unavailable (see `frontend/src/index.css`).

### Navigation
Floating navigation bar, bottom-anchored on mobile, top-right on desktop. Progress indicator shows current screen.

### Responsive / Accessibility
- Minimum supported viewport: 360 px wide.
- WCAG 2.1 AA colour contrast on all text/background combinations.
- All interactive elements have visible focus rings.
- SpeechRecognition is progressive enhancement; full functionality available via keyboard and text input.
- `aria-live` regions for transcript updates.

### Image licence
Margaret's portrait will be generated by the developer using an AI image tool under a licence that permits use in educational materials (e.g., Adobe Firefly, Midjourney with a subscription, DALL-E via OpenAI). Until that asset exists, the entry screens ship a **clearly marked original SVG placeholder** (`frontend/public/assets/margaret-portrait.svg`) whose alt text and on-canvas caption identify it as a placeholder; provenance and replacement instructions live in `frontend/public/assets/PROVENANCE.md`. No stock photo, no real person, no hotlinked image.

### Inspiration note
Lumera's visual aesthetic informed the forest palette and documentary portrait approach. No Lumera interface elements, charts, wellness dashboards or unrelated content are reproduced.

---

## 11. Security and Privacy Boundaries

| Concern | Decision |
|---|---|
| API key | Read from `GEMINI_API_KEY` env var; never in source or logs |
| Transcripts | Fictional training data only; no real-user data committed |
| Personal data | Margaret's profile is entirely fictional; no GDPR-applicable data |
| CORS | Development: `http://localhost:5173`; production: locked to actual domain |
| Session IDs | Opaque UUIDs; no information leakage |
| Gemini prompts | System prompts not returned in API responses |
| Memory | Lost on process restart (single-worker, in-memory); acceptable for prototype |
| Credentials | `.env.example` with placeholder; real `.env` in `.gitignore` |

---

## 12. Known Risks and Unknowns

| Risk | Impact | Mitigation |
|---|---|---|
| `SpeechRecognition` not available in Firefox/Safari | Degraded voice UX | Text fallback; detection banner |
| Gemini model refusal of sensitive roleplay | Margaret breaks character | Careful system prompt framing; test with probe turns |
| In-memory sessions lost on restart | Demo continuity risk | Document clearly; restart between demo runs |
| `gemini-3.8-flash` pricing increases 2027-01-01 | Cost increase for future use | Noted in submission-note; prototype use is small |
| Single worker: no horizontal scale | Load limits | Acceptable for prototype; documented |
| Evaluation Gemini call latency | Feedback screen slow to load | Show spinner; non-blocking session end response |
| Browser autoplay policy blocks TTS | No audio on first interaction | Trigger `speechSynthesis.speak` after a user gesture |

---

## 13. Single-Worker Memory Loss

This prototype runs one FastAPI process with one Uvicorn worker. All session state lives in a Python `dict` in that process's heap. If the process restarts (crash, redeploy, OS signal), all in-progress and completed sessions are lost.

**Consequence for the demo:** Start Uvicorn once, run the demo, do not restart between demo screens. Each new browser tab that calls `POST /sessions` creates a fresh Margaret session.

**Consequence for production:** A production deployment would require a persistent store (e.g., PostgreSQL, Redis). That is explicitly out of scope.

---

## 14. Voice Limitations

| Limitation | Detail |
|---|---|
| `SpeechRecognition` accuracy | Varies with microphone, accent, ambient noise |
| `speechSynthesis` voice quality | Depends on OS/browser voice pack; not Margaret-specific |
| Latency | Round-trip: STT recognition → HTTP turn → Gemini → HTTP response → TTS synthesis; expect 2–5 s |
| No streaming | Margaret's full response is generated before TTS begins |
| Language | English only in this prototype |

---

*See `api-contract.md` for endpoint specifications, `phase-roadmap.md` for implementation sequencing.*
