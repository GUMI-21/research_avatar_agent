# Research Plan

The backend now targets English-led Japanese gojuon text teaching from local
courses/ Skill scripts. One teaching-model call suggests reply/expressions for
validation and future Unity presentation; see the [backend plan](avatar_integration_plan.md).
Speech and independent emotion models have interfaces only; live Unity and
participant studies are not implemented. See the [Workspace roadmap](internship_agent_workspace_plan.md)
for the retained engineering baseline.

## Core Question

Can an emotion-model-driven 3D pedagogical avatar improve learner engagement,
perceived naturalness, social presence, and learning experience compared with a
non-emotional avatar and real teaching baselines?

## Proposed Research Focus

The research examines whether the tutor's expression fits the current teaching
objective, such as giving a hint after repeated mistakes or acknowledging a
correct answer. Three systems from the presentation inform the proposed design.

- **Affective cues (EmoBERTa)**. A candidate analyzer can use the current answer and role-labeled dialogue history to estimate cues. The teaching policy uses the lesson objective and observable answers to decide whether to act on those cues.
- **Teaching and expression planning (EmpaAva)**. Once the text baseline is stable, evaluate whether to record the teaching strategy (such as correction or a hint), affective intent (such as gentle encouragement) and expression suggestion in a structured plan. Evaluate speech style in the speech phase.
- **Motion playback (Digital Einstein)**. The model suggests semantic gestures such as a nod. The backend validates them and Unity/VRM manages states, timing, blending and motion limits. Later Unity checks cover waiting, thinking and feedback. Check listening and audio synchronization once speech is available.

## Candidate Emotion Models

- PAD/VAD model: useful for continuous expression and motion control
- OCC model: useful for teaching-context appraisal, such as encouragement after
  mistakes or praise after progress
- Emotion recognition in conversation (such as EmoBERTa): estimates cues from
  speaker-aware context. Its suitability for tutoring dialogue needs evaluation.
- LLM-assisted estimation: useful for extracting structured affective state from
  dialogue context

Version one validates the teaching model's expression/action suggestions without
a separate emotion-model call. Retain EmotionState and a replaceable analyzer
interface; model selection/evaluation are future research. Presentation intensity
is neither the third PAD/VAD dimension nor a measurement of student emotion.

## Baseline Conditions

- Text-only LLM tutor
- 3D avatar tutor without emotional expression
- Avatar tutor with same-call LLM expression suggestions (current backend baseline)
- Rule-based emotional avatar tutor
- Avatar tutor with an independent emotion analyzer providing cues and a teaching policy selecting expressions
- Real teacher instruction as a reference condition

For the three expression strategies, first hold the lesson, dialogue and tutor
reply fixed. Compare whether expressions fit the teaching situation and measure
added latency. Assess motion naturalness in Unity when available and design a
separate study for learning outcomes.

## Evaluation Metrics

- Learning gain through pre-test and post-test
- Self-reported understanding
- Engagement and motivation
- Social presence
- Trust and perceived friendliness
- Fit between expression or gesture and the teaching objective
- Naturalness of facial expressions and motion
- End-to-end latency and module-level latency

## Portfolio Goal

The implementation should also serve as an AI agent portfolio project. The
system should show tool calling, memory, workflow orchestration, tracing, and
integration with a realtime 3D client.
