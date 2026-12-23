# Research Plan: Affective Expression for an LLM Teaching Avatar

## Active focus and implementation boundary

Master's research is primary: develop and integrate the backend and Unity/VRM client in parallel on Windows for English-led Japanese kana teaching, studying coordination between teaching context and Avatar expressions/actions.
Workspace (`web/`) serves as the unified frontend for teaching monitoring, research configuration, debugging and evaluation. Everyday features follow actual user needs as a secondary job-portfolio track.
See the [Avatar plan](avatar_integration_plan.md) and [Workspace roadmap](internship_agent_workspace_plan.md).

- Phase 1 implemented: backend batches 1–12 (course discovery, Native Session binding, pinned script versions, teaching context, joint reply/expression parsing, shared HTTP/WS Runs and guards, atomic turn commits, durable `avatar_control` events, presentation lookup/preview, `web/` event compatibility and demo script) plus the Windows Unity integration loop (teaching HTTP/WS clients, UniVRM 1.0 smoothed expressions, default relaxed standing pose with subtle breathing and `nod`/`wave` presets, 1.0x portrait classroom framing, and zero-setup Play panel).
- Phase 2 (2A + 2B) implemented: editable template course scripts (`LessonTemplate` plus four-step kana pedagogy and confusable-kana stroke contrasts), server-tracked lesson progression and four expression policy conditions (`neutral` / `rule_based` / `joint_llm` / decoupled `adaptive`), independent text emotion adapters (`disabled`, deterministic `heuristic` baseline, and optional lazy-loaded local `EmoBERTa`), persisted emotion and `affective_intent` audit columns, a fixed 24-turn four-condition evaluation harness (`server/scripts/eval_teaching_policies.py`), plus Unity `Adaptive` selection, status-box affect telemetry, and World-Space blackboard chalk syncing.
- Limits and upcoming phases: offline automated evaluation verifies policy logic, safe expression bounds, pedagogical-affective alignment, latency and estimated token usage, and does not substitute for live local EmoBERTa weight benchmarks, live cloud-model teaching quality, or formal human participant studies; ASR and TTS remain protocol interfaces for Phase 3 (speech interaction, lip-sync, and avatar listening/thinking/speaking states), followed by Phase 4 (template script editing and experiment console in the existing `web/` Workspace).

## Proposed focused research question

**With teaching content and Avatar appearance controlled, do context-conditioned affective expressions improve appropriateness, naturalness and social presence over neutral and rule-based expressions?**

Use kana teaching as a repeatable task before expanding language coverage, speech, visual emotion recognition or high-fidelity face generation.
Learning gain is a subsequent question; expression preference or naturalness alone does not establish learning effectiveness.
This question and design are proposals to refine through literature analysis and supervisor discussion.

## Affect-module responsibilities and literature references

    Course state and observable answer events → teacher expression policy → semantic controls → Unity mapping and smoothing

| Layer | Near-term approach | Research extension |
| --- | --- | --- |
| Teaching events | Observable correct/incorrect/repeated-error/hint/pause events; classification needs implementation and evaluation | Evaluate classification error separately; an incorrect answer does not establish frustration |
| Emotion cues | No separate emotion model call in the initial baseline | Inspired by **EmoBERTa**, estimate conversational emotion cues using speaker-tagged dialogue context, decoupled from the teaching policy |
| Expression policy | Existing joint LLM suggestions as a baseline, plus neutral and reproducible rules | Inspired by **EmpaAva** response planning and OCC appraisal, record structured teaching strategy, affective intent and expression choices |
| Representation | Existing `expression`/`action`/`intensity`/`duration_ms` | VAD/PAD describe continuous states; FACS/AUs and ARKit describe face controls and need explicit VRM mapping |
| Presentation | Inspired by **Digital Einstein** separation: LLM suggests high-level semantic actions while Unity handles bounded strength, fade-in/out, neutral reset and safety limits | Keyframes, gaze, idle/thinking/feedback states and additional gestures when required by the research |

Selecting a teacher's expression is distinct from measuring the learner's actual emotion.
Text input currently cannot measure psychological state; `intensity` is not VAD/PAD dominance.
Retain lightweight Unity/VRM rendering and one baseline model call initially, without high-cost 3DGS rendering or default extra affect charges.

## Near-term deliverables

| Order | Backend | Unity | Workspace (`web/`) | Acceptance evidence |
| --- | --- | --- | --- | --- |
| 1: stable turn result (backend done) | Presentation records and committed-turn/state-version updates in one atomic transaction | Compare old/new DTOs and prepare teaching Session integration | Distinguish teaching Sessions from ordinary chat | Commit once on success, no completed progress on failure/cancellation |
| 2: observable end-to-end flow (backend done; Unity/Web active) | Presentation lookup, model-free preview, command IDs/expiry and `avatar_control` contract | Integrate course lookup/binding and `/avatar/chat`, show text and parameters, then consume WS events | Support `avatar_control` events, course selection and expression/fallback/latency inspection | Trace text/course version/presentation to one Run; replay must not repeat expired actions |
| 3: presentation baselines (backend & Unity done; Web console in Phase 4) | Traceable `neutral`/`rule_based`/`joint_llm`/`adaptive` (independent emotion + decoupled policy), persisted emotion/intent audit columns and 24-turn evaluation harness | Four-condition switching, affect telemetry, classroom blackboard sync, VRM expression/action and teardown cleanup | Condition setup, failure markers and minimal sanitized export | Quantitatively comparable on fixed inputs/content; safe fallback on missing channels or emotion-module errors |
| 4: pilot | Pin model/course/policy versions and stage/end-to-end timings | Record reusable stimuli and verify in Editor | Comparison examples, ratings and export workflow | Report engineering correctness, perceived expression and learning outcomes separately |

Split each item into complete batches of roughly 100 functional lines and pause after testing for review. This table does not authorize implementing everything at once.
The [Server README](../../server/README.md) owns startup, migration and validation commands.

## Proposed evaluation

1. Start offline: fix teacher replies and Avatar appearance; compare neutral, rule-based, joint-LLM and adaptive (independent emotion model + teaching policy) presentation.
   Include correct answers, first/repeated mistakes, hints and pauses; equalize duration or record differences and randomize stimuli.
2. Follow with an interactive pilot using matched lessons and a consistent script. Counterbalance conditions and record prior kana knowledge, English ability, model version and latency.
   Text-only can later address embodiment; defer a real-teacher reference to avoid too many changing factors initially.
3. Prioritize appropriateness, naturalness and social presence. Add pre/post-tests, retention and engagement for subsequent teaching evaluation.
   Also report fallback/invalid-output rates, missing/repeated actions and stage/end-to-end latency. LLM ratings do not replace human experience measures.
4. Agree on consent, data minimization, scales, primary hypotheses and sample-size rationale with the supervisor before formal participant work.
   A pilot diagnoses problems; non-significance in a small sample does not establish no effect.

A possible contribution is a traceable teaching-event expression policy with decoupled emotion cues and controlled evaluation. Novelty requires literature verification; connecting an LLM to Unity alone is not a research contribution.

## First-year Master's seminar preparation

The supplied guideline asks first-year students in the second term to survey related research, its development and unresolved problems, preferably using recent papers plus multiple related references.
Prepare a 25-minute talk and 10-minute discussion, an approximately 300–400-character abstract distributed by the specified time one week beforehand, and an approximately 2–4-page A4 report including figures distributed as instructed on the presentation day.
Include required title/presenter/supervisor details and complete references. The report needs personal criticism or proposals; it cannot be reduced slide copies or copied paper text.
These requirements come from the supplied document; subsequent course/group notices determine actual arrangements. Do not infer the presentation date from the filename.

See [literature and seminar preparation](avatar_literature_review.md) for candidates, queries and comparison/report structure.

## Parallel Workspace and portfolio boundary

Prioritize course setup, expression previews, Run auditing, version comparisons and minimal experiment exports.
Everyday functionality is secondary: candidate areas are note/RAG citation quality and sync feedback, followed by task/calendar workflows. Actual user workflows determine order; these are not all committed deliverables.
Reuse Registry, MCP, approvals, Usage and client scope while retaining the independent Native Agent portfolio baseline. Live Google-account acceptance, a full Context Inspector, OCR and Qdrant remain deferred.
Preserve existing interview notes and do not add interview Q&A automatically.
