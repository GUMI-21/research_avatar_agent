# Avatar Literature and First-year Master's Seminar Preparation

This reading shortlist supports the [research plan](research_plan.md); it is not a completed systematic review or reproduction report.
Metadata was checked against publishers or arXiv; analysis primarily covers relevant abstract, method, evaluation and limitation sections.
Published papers and arXiv preprints are distinguished. Do not infer acceptance or reproducibility from search snippets or resource-release claims.

## Suggested reading combination

Use **[1] Prompt-to-Animation as the main technical paper, [2] When Words Smile as a generation-method comparison, and [3] the educational Avatar study for evaluation design**.
This connects context-to-expression generation, alternatives to discrete labels, and learner-facing evaluation.
For a newer LLM/keyframe focus, use [4] instead, acknowledging its preprint status and additional training/mapping costs.

| Paper | Method and reading value | Transfer and critical questions |
| --- | --- | --- |
| [1] Prompt-to-Animation, MIG 2025 | OCC scenarios to LLM-generated FACS/AU timelines without custom training; model and perceptual comparisons | A practical policy starting point; scenario recognition does not establish pedagogical appropriateness or learning. Examine model-assisted scenario creation and comparison settings |
| [2] When Words Smile, EMNLP 2025 | Continuous text-to-expression generation with CTEG and EmoAva | Compare discrete labels with continuous expression; generation quality is not teaching effectiveness, and its output is not the current VRM semantic contract |
| [3] Using LLM-empowered virtual avatars…, IJETHE 2026 | Interaction modality, anthropomorphism and VR perspective with perception/load/learning measures | Useful baselines and measures; embodiment/VR findings do not isolate affect policy or establish desktop kana-learning effects |
| [4] KeyframeFace, arXiv 2025/revised 2026 | LLM semantic keyframes to ARKit animation; current version includes fine-tuning and interpolation | Interpretable keyframes; requires data/control-space adaptation rather than only zero-shot JSON prompting; ARKit is not VRM |
| [5] EmoteGPT, arXiv 2026 | Language to 3DMM/FLAME expression parameters with Txt2Emote | Separate semantics and control; the authors note FLAME representation/disentanglement limits; it is not a VRM player |
| [6] EmpaAva, arXiv 2026 | Perception, response planning and rendering joined by a structured expression plan | Shared expressive intent is relevant; small human evaluation and a multimodal system do not establish teaching effects or justify copying all modules |
| [7] One Unified Model for Diverse Tasks…, NAACL 2025 | Emotion-cause analysis using cognitive structures and consistency-based refinement | A future independent-analyzer reference; not an Avatar controller or measurement of learners' actual emotions |
| [8] TokTalk, arXiv 2026 | Streaming Audio-LLM tokens to facial animation with chunk-level latency/quality tradeoffs | Read for the speech phase; token access and training make it unsuitable as a direct replacement for the current text flow |

Transfer judgments and cross-task limitations above are this project's analysis, not claims that the papers evaluated this project.
Reproduce small input/output and mapping examples before committing to training or a specialized generator.

## Affect-module reading sequence

1. **Appraisal and teacher expression selection:** [1], then [7]. Distinguish correct emotion classification from appropriate instructional feedback.
2. **State versus control:** add foundational OCC, VAD/PAD and FACS readings. Separate appraisal, continuous affect and facial coding.
   Do not choose the final theory yet or reinterpret valence/arousal/intensity as complete PAD.
3. **Temporal/detail modeling:** [2], [4], [5]. Compare labels, keyframes and continuous parameters for interpretability, stability, compute and VRM transfer.
4. **Closed-loop/multimodal interaction:** [6], [8] later, evaluating whether perception, speech and extra calls justify their latency and complexity.

## Search queries

| Purpose | Query |
| --- | --- |
| LLM/Avatar coordination | `("large language model" OR LLM) AND ("embodied conversational agent" OR "virtual human") AND (expression OR nonverbal)` |
| Teaching/language learning | `("pedagogical agent" OR "virtual tutor") AND (LLM OR "generative AI") AND ("language learning" OR learning) AND (emotion OR "social presence")` |
| Cognitive appraisal | `(OCC OR "cognitive appraisal") AND (LLM OR "language model") AND ("facial animation" OR "virtual agent")` |
| Continuous affect | `("valence arousal dominance" OR PAD OR VAD) AND ("virtual human" OR avatar) AND (control OR expression)` |
| Parameters/keyframes | `("text-driven facial animation" OR "text-to-expression") AND (LLM OR FACS OR blendshape OR ARKit OR keyframe)` |
| Evaluation/control | `("pedagogical agent" OR "virtual tutor") AND ("affective expression" OR emotion) AND ("controlled study" OR "learning gain" OR "cognitive load")` |
| Future streaming speech | `("audio language model" OR "Audio-LLM") AND (avatar OR "facial animation") AND (streaming OR latency)` |

Japanese: `大規模言語モデル 対話アバター 感情表出`, `教育エージェント 社会的存在感 学習効果`, `感情評価モデル 表情生成`.
Discover candidates with Google Scholar/Semantic Scholar, filter recent years and inspect both relevance and recency; verify against publishers, ACL Anthology, arXiv and author pages.
Trace references backward for theory/baselines and citations forward for new work. Record publication year and preprint version separately.

## Paper-analysis card

Record question, theory, input/output, model/training, control representation, data/licensing, baselines, participants/tasks, metrics/statistics, resources and failure cases.
Ask especially:

- What separately supports recognizability, teaching appropriateness, preference and learning gain?
- Are human samples independent, and how are repeated ratings handled? Is model-generated data evaluated by the same model?
- Do comparison conditions also change voice, text, appearance or latency, preventing attribution to affect policy?
- What fails to transfer from realistic faces/FACS/ARKit/FLAME to stylized VRM?
- Which layer is reusable, what is the smallest reproduction, and is the added cost justified?

## Seminar requirements and suggested structure

According to the supplied first-year/second-term seminar guideline:

- Survey related work, its development and unresolved problems, preferably recent papers plus multiple related readings.
- Present in Japanese or English: 25-minute talk and 10-minute discussion.
- Distribute an approximately 300–400-character abstract to the specified audience by 23:59:59 on the same weekday one week before the presentation.
  Confirm the English length convention with the course/supervisor rather than assuming 300–400 English words.
- Prepare approximately 2–4 A4 pages including figures, obtain supervisor guidance beforehand and distribute as instructed on the day; reduced slide copies are not allowed.
- The abstract needs title, summary, keywords, references, presenter, supervisor, subject, time and place; introduced papers also need title/authors/venue/pages/year.
- The report also needs title, summary, keywords, presenter, supervisor, subject, time and place, complete references with clear in-text correspondence, and personal proposals/criticism.

These are requirements in the provided file. No email is sent and no presentation date is inferred from directory names; later course notices may supersede them.

Suggested title: **Context-dependent Affective Expression in LLM-driven Pedagogical Avatars: Related Work and Evaluation Challenges**.
Suggested 25-minute allocation: problem/task 3 minutes, taxonomy 4, main method/experiments 8, comparisons/criticism 5, personal research gap 3, conclusions 2.
Report structure: background/question → method taxonomy → main paper/comparisons → criticism/research question → references.
Use the implementation to explain motivation, feasibility and remaining boundaries; do not invent learner outcomes.

## Bibliography and primary sources

1. Funda Durupinar, Aline Normoyle. **Prompt-to-Animation: Generating Cognitively-Grounded Facial Expressions with LLMs**. MIG 2025, Article 15, pp. 1–19. [ACM/DOI](https://doi.org/10.1145/3769047.3769055).
2. Haidong Xu, Meishan Zhang, Hao Ju, Zhedong Zheng, Erik Cambria, Min Zhang, Hao Fei. **When Words Smile: Generating Diverse Emotional Facial Expressions from Text**. EMNLP 2025, pp. 27028–27046. [ACL Anthology](https://aclanthology.org/2025.emnlp-main.1374/).
3. Chunze Xu, Gengfeng Niu, Xiaojun Sun. **Using LLM-empowered virtual avatars in immersive virtual reality technology to enhance psychological perception and learning outcomes: the role of interaction methods, anthropomorphism types, and VR perspectives**. International Journal of Educational Technology in Higher Education, 23, Article 17, 2026. [Publisher](https://doi.org/10.1186/s41239-026-00594-w).
4. Jingchao Wu, Zejian Kang, Haibo Liu, Yuanchen Fei, Xiangru Huang. **KeyframeFace: Language-Driven Facial Animation via Semantic Keyframes**. arXiv:2512.11321v4, 2025/2026, preprint; earlier versions have a different title. [arXiv](https://arxiv.org/abs/2512.11321v4).
5. Haoran Wang, Mohit Mendiratta, Christian Theobalt, Adam Kortylewski. **EmoteGPT: 3D Human Facial Expressions from Natural Language Descriptions**. arXiv:2607.02674, 2026, preprint. [arXiv](https://arxiv.org/abs/2607.02674).
6. Jie Yang, Wenhao Xu, Shuhui Lin, Hao Fei. **EmpaAva: An Open-source Agentic 3D-Avatar Empathetic Live Chatbot**. arXiv:2608.04709, 2026, preprint. [arXiv](https://arxiv.org/abs/2608.04709).
7. Zhaoxin Yu, Xinglin Xiao, Wenji Mao. **One Unified Model for Diverse Tasks: Emotion Cause Analysis via Self-Promote Cognitive Structure Modeling**. NAACL-HLT 2025, Vol. 1, pp. 10278–10293. [ACL Anthology](https://aclanthology.org/2025.naacl-long.516/).
8. Qingcheng Zhao, Yifang Pan, Karan Singh. **TokTalk: Expressive Real-time Facial Animation from Audio-LLM Tokens**. arXiv:2605.31294, 2026, preprint. [arXiv](https://arxiv.org/abs/2605.31294).
