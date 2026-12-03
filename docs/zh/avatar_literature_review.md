# Avatar 论文阅读与修士一年生发表准备

本文为选题与阅读起点，服务 [研究计划](research_plan.md)，不是已完成的系统综述或复现报告。
论文元数据已对照出版社或 arXiv；分析范围主要为摘要、方法、实验与限制的相关章节。
期刊/会议论文与仅查到 arXiv 的预印本分开标识；不根据搜索摘要假定已录用，不保证开源资源可直接复现。

## 优先阅读组合

建议用 **[1] Prompt-to-Animation 作技术主论文 + [2] When Words Smile 作生成方法对照 + [3] 教学 Avatar 研究作实验设计对照**。
这一组合能回答“如何从语境得到表情”“为什么不只用情绪标签”“如何验证对学习者有用”。
若希望以更近的 LLM/关键帧方法为主，改用 [4]，但需说明它是预印本，且训练与 Avatar 映射成本更高。

| 文献 | 方法与阅读价值 | 本项目可借鉴 / 需要批评的点 |
| --- | --- | --- |
| [1] Prompt-to-Animation，MIG 2025 | OCC 情境 → LLM → FACS/AU 时间序列，无须自定义训练；比较模型并做人类感知实验 | 适合教师表达策略起步；情境匹配成功不代表教学恰当或学习增益。检查场景由模型辅助生成及模型比较设置的影响 |
| [2] When Words Smile，EMNLP 2025 | CTEG 连续文本到表情生成，配套 EmoAva 数据 | 比较离散标签与连续表达；生成质量不等于教学适用性，现有 VRM 语义控制也不能直接接其输出 |
| [3] Using LLM-empowered virtual avatars…，IJETHE 2026 | 教学中的交互方式、拟人化与 VR 视角，分析心理感知、认知负荷和学习结果 | 借鉴基线与学习测量；其具身化/VR 条件不能单独证明情绪策略有效，也不能直接外推桌面五十音任务 |
| [4] KeyframeFace，arXiv 2025/2026 修订 | LLM 生成语义关键帧，再生成 ARKit 动画；最新版包含微调与插值模块 | 借鉴可解释关键帧；依赖训练数据与控制空间，不是纯零样本 JSON 提示方案，ARKit 不等于 VRM |
| [5] EmoteGPT，arXiv 2026 | 用语言描述回归 3DMM/FLAME 表情参数，配套 Txt2Emote | 借鉴语义/表情参数分层；作者指出 FLAME 表达和身份解耦仍有限，不能直接作为 VRM 播放器 |
| [6] EmpaAva，arXiv 2026 | 感知、回复规划、渲染模块形成情感交互链，输出结构化表达计划 | 借鉴统一表达意图；人评规模较小，复杂多模态链不能替代教学效果证据，首版不照搬全部模块 |
| [7] One Unified Model for Diverse Tasks…，NAACL 2025 | 借助情绪认知结构进行情绪原因分析，以一致性机制修正结构 | 适合以后独立情绪分析模块的理论比较；这是原因分析任务，不是 Avatar 控制器或学生真实情绪测量 |
| [8] TokTalk，arXiv 2026 | 从流式 Audio-LLM token 生成面部动画，研究分块延迟与质量权衡 | 语音阶段再读；需要音频 token 与训练管线，当前文本链不能直接替换成此方法 |

以上“可借鉴”和跨任务限制属于本项目的分析判断，不是论文作者已经验证了本项目。
优先复现小规模输入/输出与表达映射，再决定是否引入训练或专门生成模型。

## 情感模块的阅读顺序

1. **语境评价与教师表达选择**：[1] 为主，[7] 为补充。先研究“答错后应鼓励还是中性提示”，不把情绪分类正确率等同于反馈策略正确率。
2. **连续状态与动作表示**：补读 OCC、VAD/PAD、FACS 的基础文献，区分评价机制、连续状态与面部动作编码。
   暂不选定某一种理论为最终方案，也不把现有 valence/arousal/intensity 三字段解释为完整 PAD。
3. **时序与细粒度表达**：[2]、[4]、[5]，对照离散情绪、关键帧和连续参数的可解释性、稳定性、计算成本与 VRM 可迁移性。
4. **闭环与多模态**：[6]、[8] 后读，评估新增感知、语音及模型调用的实际价值和延迟。

## 可直接使用的检索式

| 目的 | 英文检索式 |
| --- | --- |
| LLM 与 Avatar 联动 | `("large language model" OR LLM) AND ("embodied conversational agent" OR "virtual human") AND (expression OR nonverbal)` |
| 教学和语言学习 | `("pedagogical agent" OR "virtual tutor") AND (LLM OR "generative AI") AND ("language learning" OR learning) AND (emotion OR "social presence")` |
| 认知评价模型 | `(OCC OR "cognitive appraisal") AND (LLM OR "language model") AND ("facial animation" OR "virtual agent")` |
| 连续情绪状态 | `("valence arousal dominance" OR PAD OR VAD) AND ("virtual human" OR avatar) AND (control OR expression)` |
| 面部参数与关键帧 | `("text-driven facial animation" OR "text-to-expression") AND (LLM OR FACS OR blendshape OR ARKit OR keyframe)` |
| 评估与实验控制 | `("pedagogical agent" OR "virtual tutor") AND ("affective expression" OR emotion) AND ("controlled study" OR "learning gain" OR "cognitive load")` |
| 未来实时语音 | `("audio language model" OR "Audio-LLM") AND (avatar OR "facial animation") AND (streaming OR latency)` |

日文补充：`大規模言語モデル 対話アバター 感情表出`、`教育エージェント 社会的存在感 学習効果`、`感情評価モデル 表情生成`。
先用 Google Scholar / Semantic Scholar 发现候选，限制近年并分别检查相关性与新近排序；再回出版社、ACL Anthology、arXiv 和作者项目页核对。
从主论文回溯理论与基线，再查引用它的新论文；记录出版年与预印本版本，避免把旧论文的新版本误作全新工作。

## 每篇论文的分析卡

记录研究问题、理论假设、输入/输出、模型与训练需求、表示空间、数据来源/许可、基线、参与者与任务、指标/统计、代码资源和失败案例。
尤其检查：

- 表情“能被识别”、表达“适合教学”、交互“让人喜欢”、成绩“真的提高”，分别有什么证据？
- 人类样本是否独立？重复评分如何处理？模型生成的数据是否还由同一模型评分？
- 对照是否同时改变声音、文本、Avatar 外观或延迟？效果能归因于情感策略吗？
- 从真实脸/FACS/ARKit/FLAME 到卡通 VRM，哪些控制和自然度结果不能直接迁移？
- 对本项目能复用哪一层，最小复现实验是什么，新增成本是否值得？

## 发表要求与建议结构

依据用户提供的《令和7年度システム情報科学府情報理工学演習・講究指針》：

- 修士一年生后期做相关研究 survey，优先较新论文，同时阅读多篇相关文献；要说明发展现状和待解决问题。
- 使用日语或英语；报告 25 分钟、问答 10 分钟。
- 摘要约 300–400 字，发表前一周同一星期几的 23:59:59 前，按指定方式发给规定对象。
  使用英语时如何对应字数，先按课程/导师要求确认，不自行换算成 300–400 个英文单词。
- A4 报告约 2–4 页（包括图表），提前接受导师指导，当日按指定方式配布；不能直接缩印幻灯片。
- 摘要需要题目、要旨、关键词、参考文献、报告人、指导教师、科目、时间和地点；介绍论文时补齐论文题目、作者、刊物、页码和年份。
- 报告也列题目、要旨、关键词、报告人、指导教师、科目、时间和地点；末尾列完整参考文献，文内引用对应清楚，并加入自己的提言/批评。

以上为所给文件内容，不自动发送邮件，也不从目录名推断实际发表日；如课程另有新版要求，以后续通知为准。

建议题目：**LLM 駆動の教育用アバターにおける文脈に応じた感情表出：関連研究と評価課題**。
25 分钟建议分配：问题与场景 3 分钟、研究分类 4 分钟、主论文方法/实验 8 分钟、相关研究比较与批评 5 分钟、自身研究缺口 3 分钟、结论 2 分钟。
2–4 页报告可用“背景与问题 → 方法分类 → 主论文与对照 → 批评与研究问题 → 参考文献”。
自己的工程只用于解释选题、可行性和未完成边界；未做用户研究时不填造学习效果。

## 文献元数据与一手来源

1. Funda Durupinar, Aline Normoyle. **Prompt-to-Animation: Generating Cognitively-Grounded Facial Expressions with LLMs**. MIG 2025, Article 15, pp. 1–19. [ACM/DOI](https://doi.org/10.1145/3769047.3769055).
2. Haidong Xu, Meishan Zhang, Hao Ju, Zhedong Zheng, Erik Cambria, Min Zhang, Hao Fei. **When Words Smile: Generating Diverse Emotional Facial Expressions from Text**. EMNLP 2025, pp. 27028–27046. [ACL Anthology](https://aclanthology.org/2025.emnlp-main.1374/).
3. Chunze Xu, Gengfeng Niu, Xiaojun Sun. **Using LLM-empowered virtual avatars in immersive virtual reality technology to enhance psychological perception and learning outcomes: the role of interaction methods, anthropomorphism types, and VR perspectives**. International Journal of Educational Technology in Higher Education, 23, Article 17, 2026. [出版社](https://doi.org/10.1186/s41239-026-00594-w).
4. Jingchao Wu, Zejian Kang, Haibo Liu, Yuanchen Fei, Xiangru Huang. **KeyframeFace: Language-Driven Facial Animation via Semantic Keyframes**. arXiv:2512.11321v4, 2025/2026，预印本；早期版本标题不同，以所读版本引用。 [arXiv](https://arxiv.org/abs/2512.11321v4).
5. Haoran Wang, Mohit Mendiratta, Christian Theobalt, Adam Kortylewski. **EmoteGPT: 3D Human Facial Expressions from Natural Language Descriptions**. arXiv:2607.02674, 2026，预印本。 [arXiv](https://arxiv.org/abs/2607.02674).
6. Jie Yang, Wenhao Xu, Shuhui Lin, Hao Fei. **EmpaAva: An Open-source Agentic 3D-Avatar Empathetic Live Chatbot**. arXiv:2608.04709, 2026，预印本。 [arXiv](https://arxiv.org/abs/2608.04709).
7. Zhaoxin Yu, Xinglin Xiao, Wenji Mao. **One Unified Model for Diverse Tasks: Emotion Cause Analysis via Self-Promote Cognitive Structure Modeling**. NAACL-HLT 2025, Vol. 1, pp. 10278–10293. [ACL Anthology](https://aclanthology.org/2025.naacl-long.516/).
8. Qingcheng Zhao, Yifang Pan, Karan Singh. **TokTalk: Expressive Real-time Facial Animation from Audio-LLM Tokens**. arXiv:2605.31294, 2026，预印本。 [arXiv](https://arxiv.org/abs/2605.31294).
