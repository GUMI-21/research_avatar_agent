# Avatar Plan: English-Led Kana Teaching and the Unity Research Loop

## Goal and current state

The goal is English-led gojuon instruction using local Markdown Skill scripts
for demonstrations and guided conversations. Version one is text-only: one
teaching-model call returns both reply and expression suggestions, which the
server validates into semantic Unity controls. Speech and independent emotion
modules have replaceable interfaces; complete the baseline text teaching and
Unity expression-playback loop first, then introduce independent emotion
analysis and policy comparisons per the research plan.

Windows is the primary development environment, supporting synchronized backend
and Unity Editor development and live integration. The backend retains
independent HTTP, WebSocket and JSON preview validation. See the
[Workspace roadmap](internship_agent_workspace_plan.md) for the retained
baseline and the [research plan](research_plan.md).

Implemented baseline:

- courses/gojuon-en/SKILL.md: English instructions, hiragana vowels/rows and katakana review.
- CourseSelection: course/lesson IDs and en instruction / ja target language.
- TeachingTurn / AvatarControl: versioned reply/expression validation, neutral/idle defaults.
- SpeechRecognizer and SpeechSynthesizer remain protocol interfaces; EmotionAnalyzer now provides independent text emotion adapters (`disabled`, deterministic `heuristic` baseline, and optional lazy-loaded local `emoberta` with zero heavy import overhead by default).
- CourseCatalog: shared Skill parsing, allowed-root discovery/validation, course/lesson lookup and versioned in-memory snapshots, separately loaded during app creation.
- TeachingSessionRecord / TeachingRepository: one configuration per conversation, storing course/lesson, script hash, completed-turn count and state version; client-scoped creation/lookup with caller-owned transactions.
- Course listing and teaching GET/PUT: bind real courses/lessons to the client's own Native Session and pin the script hash; identical retries are idempotent, while rebinding/upgrades are rejected for now.
- TeachingService.prepare: internal request preparation rechecks binding/Native/script hash, adds bounded course context and preserves conversation/memory/RAG fields; Native and LangGraph enforce no tools/handoff.
- TeachingTurnParser and internal Native teaching mode: buffer/validate joint JSON, emit reply only, fall back to neutral for invalid avatar and attach validated teaching metadata to completion without an extra model call.
- Teaching WebSocket execution: bound Sessions reuse preparation, Native/LangGraph, Message/Run/events; an app-scoped SessionRunGuard rejects concurrent scoped Runs and binding PUTs during execution.
- POST /avatar/chat: a non-streaming HTTP bridge to the same teaching Run, returning plain reply, validated avatar, fallback reason and run_id; it shares WS/binding ownership and forbids unbound fallback to Workspace.
- Teaching success transaction: atomically commit the reply, presentation record, turn progress, successful Run status and terminal event. Publish success after commit.
- `avatar_control` event, presentation query and JSON preview: persist `avatar_control` (with deterministic `command_id`, `issued_at`/`expires_at` and `expired_action_policy=drop`) in the same teaching success transaction ahead of `run_finished`, preserving original timestamps on replay; add `GET /avatar/runs/{run_id}/presentation` and side-effect-free `POST /avatar/preview`.
- Client event compatibility and Windows disconnect fix (batch 10): resolve the WS disconnect cancellation race on `aiosqlite` writes and post-rollback `MissingGreenlet`; add `avatar_control` support in `web/` with reply-only teaching bubbles and structured Inspector auditing (expression/action/intensity/duration/fallback/expiry) without affecting ordinary Workspace chat.
- Unity U1–U4 (compiled and live-verified on Windows Unity): preserve legacy `UnityChatClient` compatibility while adding `TeachingContracts` / `TeachingApiClient` (`X-Client-ID`, idempotent Native Agent reuse, course discovery/binding, `/avatar/chat`, `/avatar/preview`), `VrmExpressionController` (UniVRM 0.131.0 smoothed weights, neutral reset and missing-channel fallback), `VrmActionController` (initial-pose-anchored bounded `nod` and safe `wave` fallback), `TeachingAvatarBridge`, and `TeachingStreamContracts` / `AvatarControlEventConsumer` / `TeachingRunWebSocketClient` (native `ClientWebSocket`, main-thread dispatch, `command_id` deduplication and fail-closed `expires_at` drop).
- Failure/cancel/disconnect/Usage regression (batch 11): shield rollback against repeated cancellation and set terminal commit guard in `RunExecutionService`; add `test_teaching_regression.py` covering bad output, invalid-avatar fallback consistency, cancellation/disconnect/replay idempotency and cross-client isolation, single-call LLM Usage tracking, and unused optional port safety.
- Windows end-to-end teaching demo and protocol handoff (batch 12): add `server/scripts/demo_teaching.py` (`--mode inprocess` offline 4-turn check including `invalid_avatar` fallback, and `--mode live` against a running server), `test_demo_teaching_script.py`, and the `Avatar Teaching API` / `avatar_control` reference section in `server/docs/api.md`.
- Unity Phase 1 live polish: add the zero-setup bottom-left `Teaching Control` panel (`Teaching (HTTP)` / `Teaching (WS)` / `Legacy`, course binding, `Nod`/`Wave`/`Reset`/`Cancel`), send synced `X-Client-ID` from `LlmConfigClient`, add default relaxed standing pose with subtle idle breathing and `wave` preset in `VrmActionController`, and tune `ClassroomEnvironment` to a crisp 1.0x portrait framing with a scaled blackboard.
- Phase 2A (editable template script & fixed rules, implemented): add `LessonTemplate` parsing/validation in `CourseCatalog`, persist `expression_policy` / `current_stage` / `current_item_index` / `consecutive_errors` / `lesson_completed` and `policy_reason`, inject template step guidance into prompts, and wire `neutral` / `rule_based` / `joint_llm` policies; add the Unity `Policy` dropdown, live stage/item progress telemetry, and runtime dynamic OS CJK/kana fallback fonts.
- Phase 2B (independent emotion module, decoupled `adaptive` policy & four-condition evaluation, implemented): add `DialogueUtterance` / `EmotionCue`, `NeutralEmotionAnalyzer` / `HeuristicEmotionAnalyzer` / lazy `EmoBertaEmotionAnalyzer`, and `EmotionSettings`; unlock EmpaAva-inspired `adaptive` policy (never mirroring student anger/sadness, zero extra calls for non-`adaptive`, exception-isolated fallback) and persist `emotion_label` / `emotion_confidence` / `emotion_latency_ms` / `affective_intent` audit columns; upgrade `courses/gojuon-en/SKILL.md` with four-step kana pedagogy and confusable-kana stroke contrasts; add the fixed 24-turn scenario suite and `server/scripts/eval_teaching_policies.py` four-condition evaluation harness; add Unity `Adaptive` selection, status-box affect telemetry, and World-Space blackboard chalk syncing in `ClassroomEnvironment` (verified via Windows Unity 6000.3.15f1 compilation).

Courses can be queried/selected through the API but are not automatically Agent Skills
and are now injected for bound Session Runs. RunExecutionService/WebSocket select teaching
from the binding; unbound WS Sessions retain the Workspace path, while HTTP teaching requires binding.
**Phase 1 (core engineering & 3D integration loop) and Phase 2 (2A template progression + 2B independent emotion module, decoupled `adaptive` policy & four-condition evaluation) are complete.** Subsequent work follows the four-phase roadmap:
- **Phase 3 (active next)**: speech interaction (`SpeechRecognizer` ASR / `SpeechSynthesizer` TTS) plus Unity lip-sync and `listening` / `thinking` / `speaking` states.
- **Phase 4 (planned)**: template course script authoring/validation/reload and experiment console integrated into the existing `web/` Personal Agent Workspace.

## 1. Experience and scope

Start with あ/い/う/え/お, continue through hiragana rows and then katakana pairing.
Dakuten, combined kana, grammar and listening/speaking assessment are deferred.

Use short explanation → demonstration → one question → wait → hint/feedback/review.
Scripts guide teaching; the server controls selected lessons and confirmed
progress. Showing a character is not evidence of mastery. Text feedback must not
claim to hear pronunciation, assess handwriting or measure the student's feelings.

Use same-call LLM expression suggestions as the baseline for later experiments.
Use fixed dialogues from the same lesson to check the reply and expression after a
first correct answer, a first mistake, repeated mistakes and a request for help.
For example, after repeated mistakes, give a gentle correction and one hint, with
a neutral expression or a small nod. See the [research plan](research_plan.md) for
structured planning of teaching strategy, affective intent and future speech style,
and for comparisons with rules and independent emotion analysis.

| Stage | Deliverable | Acceptance |
| --- | --- | --- |
| A: course text | Discover/bind courses, reuse Native, multi-turn English guidance | Course/lesson versions, context, client scope, messages/Runs |
| B: expression controls | Same-call expression parsing, mapping, durable events and JSON preview | Bounds, neutral fallback, cancellation, expiration/deduplication |
| C: closeout & integration | Failure regression, Windows backend & Unity live demo | Repeatable text teaching, live expression/action playback, Usage/latency and boundaries |

Teaching control frontend capabilities (such as course script authoring/management,
run monitoring and expression-event auditing) live inside the existing Personal Agent
Workspace web app (`web/`) rather than a separate frontend; 3D rendering and live
animation playback are developed and integrated in parallel in the Windows Unity client.
The current stage adds event compatibility and run-audit visibility in `web/`;
course script authoring/editing UI is planned as a later Workspace capability (not yet implemented).
Speech services, independent emotion-model integration and formal participant
studies belong to the next research phase (see the [research plan](research_plan.md)).
Preserve legacy Unity and Workspace; live Google-account validation remains deferred.

## 2. Local course directory

    courses/
      gojuon-en/
        SKILL.md

Use YAML frontmatter and Markdown compatible with SkillCatalog. name is course_id.
Metadata includes display name, instruction_language=en, target_language=ja,
lesson_ids, scenarios and empty recommended_tools. Matching headings identify lessons such as
hiragana-vowels.

- CourseCatalog reuses Skill parsing and validates language, lessons, size and version. Retained internal metadata does not change public Skill API fields.
- courses is project teaching content, not a global Codex Skill installation or automatic enablement for all Workspace Agents.
- Accept IDs only and resolve under administrator-approved roots; reject traversal, symlink escapes and arbitrary file reads.
- Selectable lessons must be declared and match exactly one unindented level-two heading (## lesson-id) outside code fences; support headings cannot be selected.
- CourseSelection validates format and CourseCatalog.resolve rejects missing courses/lessons; TeachingService uses this check for initial binding.
- Immutable course snapshots and bounded reads are implemented. Refresh replaces the complete catalog only after validation; failure retains the old catalog.
- Original-byte hashes accompany content. Edits require explicit refresh. Runs already check the bound hash before execution. Lesson changes and version migration are deferred.
- Courses are public administrator-provided material. Student messages/state remain client-scoped.
- Skills cannot grant tools or override server output schemas.

Kana/romaji were checked against the [MEXT chart](https://www.nihongo-ews.mext.go.jp/contents_files/download/?cfid=106&content_id=421)
and [Japan Foundation resources](https://www.erin.jpf.go.jp/en/extra/syllabary/).
Teaching prompts and sequence are project-authored.

## 3. Architecture

This is the implemented backend teaching flow; client event compatibility and Unity playback remain for later batches and live acceptance.

    Avatar API → CourseCatalog / TeachingService → existing RunExecutionService
      → course snapshot, recent dialogue, existing memory/RAG → Native / LangGraph
      → one LLM response {reply, avatar}
      → TeachingTurnParser → validation/mapping → assistant_delta (reply only)
      → commit result/progress → avatar_control → publish successful Run event

- CourseCatalog owns scripts, lessons and versions, not conversation execution.
- Personal Agent Workspace (`web/`) serves as the unified frontend for both ordinary workspace workflows and integrated teaching control/monitoring (currently targeting stream-event compatibility and audit monitoring first; script authoring/management UI is planned later under server directory and schema constraints).
- TeachingService owns binding/lesson/progress; Repository queries and Service transactions remain separate.
- Reuse runtime=native, not a duplicate teaching Runtime.
- TeachingTurnParser validates output and falls back for invalid expressions; current semantics use AvatarControl bounds, and future presentation policy does not assess student psychology.
- Disable teaching tools/automatic handoff initially and reject unauthorized calls at execution too.
- Retain LangGraph orchestration; ordinary Workspace does not enable teaching completion.
- Do not automatically write progress/guessed affect into Agent memory. Lessons cannot bypass permissions.

### Implemented internal request preparation

TeachingService.prepare accepts an internal RuntimeRequest, not a client-selected mode.
It rechecks client-scoped teaching state/Session, current Agent identity and Native runtime,
rejecting a different target Agent. It resolves the course/lesson and checks the bound hash;
removed or changed scripts are rejected, not silently upgraded.
The complete course body and server-selected lesson, script/state version and committed-turn
count form a preparation section capped at 8,000 characters. Reject over-budget scripts rather
than truncate an output contract. This caps the course section, not total request tokens.
The complete script is sent with the selected lesson identified; actual teaching quality and
instruction following still need separate live-model acceptance.

The copied request uses mode=teaching and no handoff candidates while preserving conversation,
memory, RAG and model fields. Existing assembly owns their scope and individual budgets.
Preparation does not call a model, create Run/Message records or update progress.
Native offers no tools and rejects unsolicited tool/delegation calls; greetings keep teaching
instructions. LangGraph rejects both manual and runtime-requested handoffs without executing
the target. Workspace defaults to mode=workspace and retains existing behavior.
RunExecutionService prepares teaching before creating a Run or user Message, rejecting
unavailable/changed scripts or a different/non-Native target early. Teaching does not load
other Agents' runtime contexts or Workspace Agent Skills; it preserves the bound Agent's
recent conversation, memory and RAG with separate course instructions.

### Implemented joint parsing and text transport

TeachingTurn is complete JSON. Internal Native teaching mode buffers at most 65,536
raw characters including escaping/whitespace, rejecting overflow instead of streaming
partial teaching text. First validate the object/version/top-level fields and nonblank
reply (at most 10,000 characters), then avatar. Invalid avatar alone preserves reply
and replaces the complete control with neutral/idle and zero intensity/duration,
with reason invalid_avatar. Missing/partial avatar uses contract defaults without a
fallback; explicit null/invalid values trigger fallback.
Reject malformed/duplicate-key JSON, nonstandard NaN/Infinity, extra top-level fields,
invalid replies/versions, Markdown fences or explanatory wrappers; do not salvage fragments.

Success emits one assistant_delta containing only the validated reply. run_finished.payload.teaching
contains output version, validated avatar and fallback_reason, not duplicate reply or invalid raw
parameters. Executable avatar controls are emitted by the execution service as durable
`avatar_control` events (with deterministic `command_id` and expiration) in the success transaction;
Unity playback and client deduplication still need live acceptance. The execution service
updates turn progress in the success transaction.
Provider/validation failure discards buffered text without a success terminal; cancellation
propagates. If provider information was received before failure, emit existing usage status
(reported when available, otherwise unavailable) without retrying or adding model calls.
Errors/fallback logs expose only safe reasons/types, not raw JSON or Pydantic input details.
Workspace incremental streaming is unchanged; incremental teaching JSON parsing is deferred.

### Implemented WebSocket bridge and Session guard

Bind a course using PUT, then send the existing send_message (session_id/content) to
/api/v1/ws?client_id=...; there is no new WS command or client-selected mode. The binding
selects teaching; Message stores plain reply and completion events persist presentation
metadata. The success transaction also stores a separate presentation record and advances turn progress.
The app-scoped guard claims (client_id, session_id) and rejects busy requests immediately
instead of queueing stale messages. All production WS Session Runs share it, as do binding
PUTs. Cross-connection conflicts return session_busy; same-connection tasks retain
run_in_progress. Preparation failures return not_found or teaching_conflict. Bound Sessions
without a catalog/shared guard fail closed rather than reverting to ordinary chat;
binding PUT returns 503 if the shared guard is missing.

Success, failure, cancellation and early consumer close close inner graph iterators and
release ownership. Disconnect cleanup shields against repeated outer cancellation and
awaits task cleanup. Early close records a cancelled terminal; interrupted database work
is rolled back before cancellation state is written. Once the success commit starts,
the service waits for the database outcome.
This is single-process, single-event-loop memory ownership, not a distributed lock or
cross-process recovery. Use one Server worker for this demo. Local cancellation does not
guarantee upstream billing stops. HTTP teaching now uses the same service and guard.

### Implemented HTTP teaching bridge

POST /api/v1/avatar/chat requires X-Client-ID and JSON containing only session_id/message.
After trimming, both must be nonblank; limits are 36/10,000 characters respectively.
The response contains schema_version, session_id, run_id, reply, avatar and fallback_reason.
TeachingChatService drains the same RunExecutionService.stream without direct LLM calls,
duplicate Message/Run writes or double locking. Binding is required while holding ownership.
Only a fully consumed success with complete presentation metadata returns 200, never partial reply.
Usage stays in Run and is available through /api/v1/usage/runs by matching run_id, rather
than duplicating accounting fields in the teaching response.

Missing bindings/resources, cross-client requests or unavailable courses return 404;
busy Sessions/Native/version conflicts return 409; invalid input 422; missing dependencies/runtime 503;
model configuration errors 400, timeouts 504 and bad output/provider failures 502.
Unclassified internal errors return a sanitized 500. Do not expose raw model output/provider
error bodies. Failed Runs/received Usage remain in the shared pipeline, without retries.
HTTP returns one complete result, not live progress; client disconnect does not promise immediate
upstream cancellation. Use WS for live status/cancel. The old /unity/chat API is unchanged.
Unity can start integrating this text endpoint, but action commands/scenes still need later acceptance.

## 4. First-batch contracts

| Contract | Implemented fields/bounds |
| --- | --- |
| CourseSelection | Default course_id=gojuon-en, lesson_id=hiragana-vowels; en/ja languages; extra fields rejected |
| TeachingTurn | schema_version=1; nonblank reply up to 10,000 characters; neutral avatar default |
| AvatarControl | Existing expression/action semantics; finite intensity in [0,1], integer duration_ms in [0,60000]; extras rejected |
| SynthesizedSpeech | Internal future TTS audio bytes/media_type |
| Optional ports | ASR transcribe, TTS synthesize, EmotionAnalyzer analyze; explicit language, no implementation |

Retain neutral/happy/sad/angry/relaxed/surprised and idle/nod/wave. Policies can
use a smaller neutral/happy/gentle-nod subset. These are tutor presentation
suggestions, not student emotion recognition. Intensity is not a PAD/VAD third
dimension; valence/arousal or confidence estimates are not required.

Example, also included in the course:

    {"schema_version":1,"reply":"That's right! い is i. Which character is u?","avatar":{"expression":"happy","action":"nod","intensity":0.35,"duration_ms":800}}

Optional modules can later be injected; they are not registered/called by default
and require no current keys. EmotionAnalyzer returns the existing EmotionState;
a future policy decides whether to use it. No arbitrary client code, additional
model calls, audio storage or service dependencies are introduced for these ports.

## 5. Resources/APIs

Reuse Agent, Session, Message, Run and RunEvent, filtering persistent resources
by client_id plus IDs.

- Implemented GET /api/v1/avatar/courses: allowed-course/lesson metadata, excluding script bodies, internal metadata and server paths.
- Implemented GET/PUT /api/v1/avatar/sessions/{session_id}/teaching: read or initially bind a course/lesson; an empty PUT object selects default vowels, with the version set by the server.
- Implemented POST /api/v1/avatar/chat: text teaching for a bound Native Session; reply, run_id and validated presentation.
- Implemented reuse of /api/v1/ws?client_id=... to resolve teaching behavior from Session configuration.
- Implemented POST /api/v1/avatar/preview: validate/map suggestions into a preview control payload (falling back to neutral on invalid avatar) without model calls or Session mutation.
- Implemented GET /api/v1/avatar/runs/{run_id}/presentation: client-scoped lookup of persisted presentation output and matching command_id.

Retain X-Client-ID/WS scope, not authentication; the course list is shared public administrator metadata.
Missing configurations/resources, cross-client access and unavailable courses/lessons return 404;
non-Native binding returns 409, invalid input 422. Identical course/lesson/hash PUTs preserve
progress, version and timestamps. Lesson changes or script upgrades return 409 pending
rules for switching lessons and migrating versions. Stored configurations remain readable after catalog
removal for audit, but PUT still validates the catalog; old script execution is not guaranteed.
Legacy POST /api/v1/unity/chat remains unchanged; Unity must explicitly migrate
to the new pipeline rather than silently changing its neutral/idle behavior.

The teaching_session_states extension table now uses session_id as its primary
and foreign key, allowing one configuration per conversation. completed_turns
starts at 0 and counts committed turns, not mastery. state_version starts at 1.
At successful completion, check the binding and state version used during
generation and increment the turn count and state version by one.
course_version stores the script SHA256 at binding time, not an archived script.
Binding and each HTTP/WS teaching execution validate the course, Native runtime and bound script version.
Repository methods only flush; Service commits/rolls back and logs successful commits.
Primary-key conflicts return 409 so callers can retry.
`teaching_presentations` stores the course, lesson and script version, output
version, validated controls and fallback reason. Use run_id to link to the
existing reply, Usage and latency records.
Courses are read-only to conversations.

## 6. Correctness

- **Language/quality:** require English explanations while allowing Japanese/romaji. Language metadata validation is not proof of output quality; live-model acceptance is separate.
- **Joint generation:** reply/expressions share one call and existing Provider Usage, with no mandatory second affect charge.
- **Parsing/fallback:** validate usable reply first. Invalid avatar alone preserves reply with a logged neutral fallback. Broken JSON/missing or blank reply/generation failures fail rather than fabricate teaching. Native parsing is wired to teaching HTTP and WS.
- **Terminal order (batch 8)**. Commit the teaching reply, presentation, turn progress, successful Run status and unique run_finished event in one transaction. Publish the terminal event after the commit succeeds.
- **Cancellation/concurrency**. Teaching HTTP/WS share an active-Run guard. Cancellation before commit or a failed commit rolls back the teaching result for that turn. If cancellation occurs during commit, the database outcome determines the terminal state. A reconnect can replay a committed success event. Check the state version when updating progress.
- **Replay (batch 9):** implemented durable `avatar_control` events with deterministic `command_id` (`avatar:{run_id}`), `issued_at`, `expires_at` and `expired_action_policy=drop`. Replay preserves original timestamps to restore state without repeating expired one-shot actions; Unity behavior still needs live acceptance.
- **Data/permissions:** lessons, answers and suggestions cannot expand permissions. No hidden chain of thought, secrets or full sensitive content in ordinary logs.
- **Traceability:** course/lesson/hash, output version, model, Usage status, latency and fallback. Report engineering, live teaching and Unity acceptance separately.

## 7. Batches

Target roughly 100 functional lines per batch, excluding tests, repeated
declarations, comments/docs. Split further when necessary, without calendar dates.
Each backend batch runs appropriate tests/full unittest and pauses for review.

| Batch | Complete change | Areas | Acceptance |
| --- | --- | --- | --- |
| 1 (implemented) | Course seed, selection/reply/expression contracts, optional ports | courses/, schemas/, adapters/avatar/ | Real script parsing, valid example, bounds, legacy compatibility |
| 2 (implemented) | CourseCatalog/lesson discovery and root settings | services/courses.py, core/settings.py | Roots, language/lessons, size, version, escape rejection |
| 3 (implemented) | Teaching state/model/migration/Repository | models/, migrations/, repositories/ | Client scope, Session binding, course version, progress defaults and rollback |
| 4 (implemented) | Course lookup and initial teaching-binding REST | services/teaching.py, api/ | Real course selection, Native binding, client isolation, idempotency/conflicts; rebinding/upgrades deferred |
| 5 (implemented) | Internal teaching request/context/policy preparation | services/teaching.py, adapters/agent/, orchestration/ | Course budget/version, preserved memory/RAG, no tools/handoff, Workspace regression; public wiring deferred |
| 6 (implemented) | Joint-output parser/plain reply/fallback | services/teaching_output.py, adapters/agent/native.py | No raw JSON leakage, invalid-avatar fallback, bad-reply failure, buffer bounds and retained Usage |
| 7A (implemented) | WS teaching bridge/shared Session guard | services/run_execution.py, services/session_run_guard.py, api/ | Multi-turn, binding selection, cross-connection/binding conflicts, preflight, cancel/disconnect cleanup |
| 7B (implemented) | HTTP Native bridge | schemas/, services/teaching_chat.py, api/routes/teaching.py | Same WS execution/guard, bidirectional HTTP/WS conflicts, Message/Run, sanitized errors; stage A engineering |
| 8 (implemented) | Presentation storage and teaching success transaction | models/, migrations/, repositories/, services/ | One presentation and one turn increment per run_id, recorded course version, checked state version, commit failure and cancellation coverage |
| 9 (implemented) | Avatar events/query/preview | schemas/avatar.py, schemas/run_stream.py, services/run_event.py, services/run_execution.py, api/ | Fields, expiration, durable replay, deduplication contract and side-effect-free preview |
| 10 (implemented) | Client event compatibility/stream integration | web/src/, server/app/services/ | Reply-only teaching, `avatar_control` support, Windows disconnect fix, ordinary chat unchanged; B |
| 11 (implemented) | Failure/cancel/disconnect/Usage regression | tests/test_teaching_regression.py, services/run_execution.py | Terminal correctness, shielded rollback, no duplicate cost/state/actions, unused ports harmless |
| 12 (implemented) | Windows end-to-end teaching demo & protocol docs | server/scripts/demo_teaching.py, server/docs/api.md, tests/ | Offline/live multi-turn demo, presentation/preview/Usage checks, API & boundary docs; C |

Speech and separate emotion Providers are not implemented in batches 10–12; once
the live loop closes, introduce an independent text emotion model (e.g., EmoBERTa
candidate) and affective teaching policy comparisons per the
[research plan](research_plan.md).
Split batch ten into reviewable backend/frontend changes as needed.

### Parallel Unity development and live integration

Unity already has VRM loading, a classroom, provider/model settings and chat UI;
do not rebuild those screens. It still uses legacy `/unity/chat`. Implement in
reviewable batches in parallel with backend batches 10–12 on Windows:

1. New teaching API Client/DTOs: send `X-Client-ID`, create or reuse an owned
   Native Agent/Session, query and bind a course, then call `/avatar/chat`. The
   arbitrary `unity-demo` ID and legacy ChatResponse (`request_id`/`emotion`) do
   not fit the new protocol (`run_id`/`avatar`/`fallback_reason`).
2. Verify English text teaching and visible error feedback first, then map
   semantic controls onto VRM expressions supported by the model, falling back
   to neutral for missing channels. Smoothing and neutral reset belong in the
   client presentation layer; never let the model output bone paths or Unity code.
3. Add stop/destruction cleanup for limited actions such as nodding; base local
   bone rotation on the initial pose with explicit coordinate and UniVRM
   update-order notes so repeated actions do not accumulate.
4. Connect to the implemented WebSocket `avatar_control` events for live status
   and cancellation; deduplicate by `command_id` and respect `expires_at` /
   `expired_action_policy=drop` so replayed events restore state without
   replaying stale one-shot actions. Closing an HTTP request does not guarantee
   immediate upstream cancellation.
5. After text and playback close cleanly, add neutral/rule/LLM/adaptive
   (independent emotion + policy) conditions and fixed-material evaluation per
   the [research plan](research_plan.md).

Workspace adds course selection and presentation debugging in parallel, followed
by research configuration and sanitized export; see the
[Workspace roadmap](internship_agent_workspace_plan.md).

## 8. Acceptance and limits

The [Server README](../../server/README.md) owns commands: `.venv/Scripts/python.exe`
with `$env:PYTHONUTF8 = "1"` on Windows (`.venv/bin/python` remains supported on
Mac); migrate before startup and run full backend unittest per batch.
Mock/controlled models verify plumbing, not teaching accuracy or actual model behavior.

Cases include vowels, correct/incorrect answers, hints/review/pause, rejecting
lesson changes on a bound Session, course-version conflicts, cross-client rejection,
invalid JSON/expressions, cancellation and replay. With a live model, use fixed
dialogues to check English explanations, kana/romaji accuracy, one question at a
time, feedback quality and whether expressions fit the teaching objective.

Backend tests do not replace live Unity verification; compilation, scenes,
UniVRM APIs, actual expression weights, action stop/deduplication, coordinates,
interpolation and naturalness must be accepted in the Windows Unity Editor.
Speech/audio sync remain deferred; participant studies and independent emotion
model selection remain in the research plan, and presentation parameters are not
measurements of student emotion.
