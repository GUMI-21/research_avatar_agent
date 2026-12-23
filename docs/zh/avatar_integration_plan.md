# Avatar 开发计划：英语五十音教学与 Unity 研究闭环

## 当前目标与状态

目标已确定：用英语讲解日语五十音，依据本地 Markdown Skill 脚本进行教学演示及引导式对话。
首版采用文本输入/输出，由教学大模型同一次调用返回回复和表情建议，后端校验后转换为 Unity 可消费的语义参数。
语音和独立情绪模块已预留可替换接口；当前先跑通后端与 Unity 的基础文本教学和表情播放闭环，再按研究计划接入独立情绪模型与策略对照。

主开发环境为 Windows，支持后端与 Unity Editor 同步开发及实机联调；后端继续保持 HTTP、WebSocket 与 JSON 预览的独立验收。
Workspace 工程基线见 [路线图](internship_agent_workspace_plan.md)，研究方向见 [研究计划](research_plan.md)。

已实现基线：

- 仓库根目录 courses/gojuon-en/SKILL.md：英文教学脚本，覆盖平假名元音、其余行及片假名复习。
- CourseSelection：课程/课节 ID、英语讲解和日语学习目标的契约。
- TeachingTurn / AvatarControl：版本化回复与模型表情参数的严格校验，缺省使用 neutral/idle。
- SpeechRecognizer、SpeechSynthesizer 仍为协议接口；EmotionAnalyzer 已提供独立文本情绪识别适配器（`disabled`、`heuristic` 确定性基线、以及按需懒加载本地 `EmoBERTa` 适配器，默认零重依赖）。
- CourseCatalog：复用 Skill 解析器，在允许目录发现和校验课程/课节，维护版本化内存快照；Server 创建应用时单独加载课程目录。
- TeachingSessionRecord / TeachingRepository：每个对话一份教学配置，保存课程/课节、脚本哈希、已提交轮数和状态版本；创建/查询按 client_id 隔离，由调用方提交事务。
- 课程列表及教学配置 GET/PUT：仅允许自己的 Native Session 绑定真实课程/课节，固定脚本哈希；同配置重复请求幂等，切课/升级暂拒绝。
- TeachingService.prepare：内部准备教学请求，复核绑定/Native/脚本哈希，注入有预算的课程上下文，保留已有对话/记忆/RAG 字段；Native 与 LangGraph 强制禁止工具和转交。
- TeachingTurnParser 与 Native 内部教学模式：收齐并校验联合 JSON，仅发送纯 reply；表情无效回退中性，完成事件携带校验后的教学结果，不额外调用模型。
- 教学 WebSocket 执行链：已绑定 Session 自动复用教学准备、Native/LangGraph、消息/Run/事件；应用级 SessionRunGuard 拒绝同作用域的并发 Run 和运行中绑定 PUT。
- POST /avatar/chat：非流式 HTTP 桥接同一教学 Run 链，返回纯回复、校验后表情、降级原因和 run_id；与 WS/绑定 PUT 共用守卫，未绑定会话不允许降级到普通聊天。
- 教学成功事务：原子提交回复、呈现记录、轮次进度、Run 成功状态和终态事件。提交成功后才对外发送成功终态。
- `avatar_control` 事件、呈现查询与 JSON 预览：教学成功事务在同一提交中写入 `avatar_control`（含确定性 `command_id`、`issued_at`/`expires_at` 与 `expired_action_policy=drop`）并紧邻 `run_finished` 前发出，重放保留原时间戳；新增 `GET /avatar/runs/{run_id}/presentation` 与无副作用 `POST /avatar/preview`。
- 客户端事件兼容与 Windows 断连修复（批次 10）：修复 WS 断连取消打断 `aiosqlite` 写锁与回滚后 `MissingGreenlet` 竞态；`web/` 正式兼容 `avatar_control` 扩展事件，教学聊天气泡仅展示纯文本 `reply`，Inspector 展示呈现参数、降级原因与过期状态，普通 Workspace 不受影响。
- Unity U1–U4（已通过 Windows Unity 编译与实机验收）：保留旧 `UnityChatClient` 兼容，新增 `TeachingContracts` / `TeachingApiClient`（`X-Client-ID`、幂等复用 Native Agent、课程发现/绑定、`/avatar/chat` 与 `/avatar/preview`）、`VrmExpressionController`（UniVRM 0.131.0 平滑表情权重过渡、到期回中性与缺失通道回退）、`VrmActionController`（基于初始局部姿态的有界 `nod` 点头与 `wave` 安全回退）、`TeachingAvatarBridge` 及 `TeachingStreamContracts` / `AvatarControlEventConsumer` / `TeachingRunWebSocketClient`（原生 `ClientWebSocket`、主线程分发、`command_id` 去重与 `expires_at` 过期丢弃）。
- 错误/取消/断连/用量专项回归（批次 11）：加固 `RunExecutionService` 取消回滚防二次取消与终态标志，新增 `test_teaching_regression.py` 覆盖坏输出、非法 avatar 回退一致性、取消/断连/重放幂等与跨 client 隔离、单次 LLM 用量对照及可选端口零副作用。
- Windows 端到端教学演示与协议交付（批次 12）：新增 `server/scripts/demo_teaching.py`（支持 `--mode inprocess` 离线 4 轮复现含 `invalid_avatar` 降级与 `--mode live` 真实模型联调）及 `test_demo_teaching_script.py`，并在 `server/docs/api.md` 补全 `Avatar Teaching API` 与 WS `avatar_control` 协议文档。
- Unity 第一阶段联调收口：新增左下 `Teaching Control` 零配置一键 Play 面板（支持 `Teaching (HTTP)` / `Teaching (WS)` / `Legacy` 切换、课节绑定、`Nod`/`Wave`/`Reset`/`Cancel` 按钮）、修复 `LlmConfigClient` 统一发送 `X-Client-ID`、升级 `VrmActionController` 自然放松默认站姿+呼吸微动+`wave` 挥手、以及 `ClassroomEnvironment` 1.0x 原生清晰半身教室构图与黑板缩放。
- 第二阶段 2A（模板教学脚本与固定规则策略，已完成）：扩展 `LessonTemplate` 与 `CourseCatalog` 校验，持久化 `expression_policy` / `current_stage` / `current_item_index` / `consecutive_errors` / `lesson_completed` 与 `policy_reason`，实现服务端模板步进上下文注入与 `neutral` / `rule_based` / `joint_llm` 固定规则策略引擎；Unity 端接入 `Policy` 下拉框、实时阶段/条目进度展示与运行时动态 CJK/假名回退字体。
- 第二阶段 2B（独立情绪模块、解耦 `adaptive` 策略与四组对照评测，已完成）：新增 `DialogueUtterance` / `EmotionCue`、`NeutralEmotionAnalyzer` / `HeuristicEmotionAnalyzer` / 懒加载 `EmoBertaEmotionAnalyzer` 及 `EmotionSettings`；实现 EmpaAva 风格解耦 `adaptive` 策略（绝不镜像学生愤怒/沮丧，非 `adaptive` 零额外调用，情绪模块异常自动隔离降级）并持久化 `emotion_label` / `emotion_confidence` / `emotion_latency_ms` / `affective_intent` 审计列；升级 `courses/gojuon-en/SKILL.md` 为四步微循环真实五十音教学法与高频易混假名对照；新增 24 轮固定多情绪场景集与 `server/scripts/eval_teaching_policies.py` 四组条件自动化对照评测脚本；Unity 端新增 `Adaptive` 选项、状态框情绪/意图追踪与 `ClassroomEnvironment` 黑板上方安全区 World-Space 板书联动（已通过 Windows Unity 6000.3.15f1 编译验证）。

课程已可通过 API 查询和选择，但不自动注册为普通 Agent Skill。
RunExecutionService 与 WebSocket 已根据 Session 绑定启用教学模式；未绑定 Session 继续普通 Workspace 路径。
**第一阶段（基础工程与 3D 联调闭环）与第二阶段（2A 模板步进 + 2B 独立情绪模块、解耦 `adaptive` 策略与四组对照评测）均已完成。** 后续按四阶段蓝图推进：
- **第三阶段（当前下一步）**：接入已预留的语音模块（ASR/TTS）与 Unity 口型同步、`listening`/`thinking`/`speaking` 状态。
- **第四阶段（后续）**：在现有 `web/` Workspace 中完善模板教学脚本在线编写/校验/热刷新与实验控制台。

## 一、课程体验与首版范围

学习者通过英文对话认识、回忆和练习日语假名。首个演示从 あ/い/う/え/お 开始，
之后按行练习平假名，再进行片假名配对复习；浊音、拗音、语法与听说评测后置。

每轮使用“简短讲解 → 示范 → 一个问题 → 等待回答 → 提示/反馈/复习”的流程。
课程脚本提供教学方法；课节选择和已确认进度由服务端维护，不因模型声称完成而自动认定掌握。
只根据文本回答提供反馈，不声称已听到发音、识别笔迹或测量学生真实情绪。

首版保留同轮 LLM 表情建议作为后续实验基线。用同一课节的固定对话覆盖首次答对、首次答错、连续答错和请求提示，检查回复和表情是否符合当前教学目的。例如，连续答错时给出温和纠正和一条提示，选择中性表情或轻微点头。
教学策略、表达意图和未来语音风格的结构化规划，以及规则和独立情绪模型的对照，见 [研究计划](research_plan.md)。

| 阶段 | 目标 | 验收 |
| --- | --- | --- |
| A：课程文本链 | 发现本地课程、绑定 Session、复用 Native、多轮英文引导 | 课程/课节版本、上下文、client 隔离、消息与 Run |
| B：表情控制链 | 解析同轮模型表情、映射参数、持久事件与 JSON 预览 | 范围校验、中性回退、取消、去重与过期动作规则 |
| C：收口与联调 | 完整异常回归、Windows 后端与 Unity 联调演示 | 可重复文本教学、表情/动作实机播放、Usage/耗时与边界 |

教学控制前端（如课程脚本编写/管理、教学运行监控与表情事件审计）复合在现有 Personal Agent Workspace（`web/`）中，不另建独立 Web 前端；3D 渲染与实际动画播放由 Unity 客户端在 Windows 环境下同步开发联调。
当前阶段在 `web/` 中先完成事件兼容与运行监控展示；课程脚本编写/编辑 UI 规划为 Workspace 内的后续前端能力（尚未实现）。
语音服务、独立情绪模型接入和正式用户研究属于下一阶段研究扩展（见 [研究计划](research_plan.md)）。
保留旧 Unity API 和普通 Workspace；Google 真实账号联调继续后置。

## 二、本地课程目录

    courses/
      gojuon-en/
        SKILL.md

课程文件使用 YAML frontmatter 和 Markdown 正文，格式兼容现有 SkillCatalog。
name 作为 course_id；metadata 包含展示名、instruction_language=en、target_language=ja、
lesson_ids、适用场景及空 recommended_tools。正文用对应课节 ID 标题组织，例如 hiragana-vowels。

- CourseCatalog 已复用现有 Skill 解析能力，校验课程语言、课节、大小和版本；通用 Skill 元数据仅内部保留，不改变公共 Skill API。
- courses 是项目教学资源目录，不是给 Codex 安装全局 Skill，也不自动加入所有 Workspace Agent。
- 服务端仅接受 ID，通过管理员允许的根目录解析文件；禁止路径穿越、符号链接逃逸及任意文件读取。
- 目录只认可 lesson_ids 声明、且在代码围栏外恰好出现一次的无缩进二级标题（## lesson-id），辅助标题不能被选择。
- CourseSelection 校验 ID 格式；CourseCatalog.resolve 进一步拒绝不存在的课程或课节，TeachingService 在首次绑定时使用该校验。
- 课程对象为不可变快照，读取文件有字节上限；刷新在全部校验成功后原子替换，失败保留旧目录。
- 内容与原始字节哈希一起保存；文件编辑后显式刷新才生效。执行前已核对绑定哈希，切课和版本迁移后置。
- 初版课程为公开的管理员提供内容；学生消息和教学状态仍按 client_id 隔离。
- Skill 只提供教学指令，不扩大工具权限，也不能覆盖服务端输出契约。

字表已参考 [文部科学省假名字表](https://www.nihongo-ews.mext.go.jp/contents_files/download/?cfid=106&content_id=421)
与 [国际交流基金资源](https://www.erin.jpf.go.jp/en/extra/syllabary/) 核对；教学流程和提示为项目自行编写。

## 三、架构与职责

以下为当前后端教学链路；前端事件兼容与 Unity 播放待后续批次及实机验收。

    Avatar API → CourseCatalog / TeachingService → 已有 RunExecutionService
      → 课程快照、近期对话、现有记忆/RAG → Native / LangGraph
      → 同一次 LLM 生成 {reply, avatar}
      → TeachingTurnParser → 校验/映射 → assistant_delta（仅 reply）
      → 提交结果与教学状态 → avatar_control → 发布 Run 成功终态

- CourseCatalog 负责脚本/课节发现和版本，不承担对话执行。
- Personal Agent Workspace（`web/`）作为统一前端，承载普通工作台以及复合其中的教学控制与运行监控（当前先接入流式事件兼容与审计监控；脚本编写与管理界面作为后续计划，落地时仍须遵循服务端目录边界与格式校验）。
- TeachingService 管课程绑定、当前课节及进度；Repository 管查询，Service 管事务。
- Native/LLM Adapter 负责生成回复；教学继续使用 runtime=native，不新增重复的教学 Runtime。
- TeachingTurnParser 校验结构化输出并回退无效表情；当前沿用 AvatarControl 的语义范围，后续呈现策略不预测学生心理状态。
- 首版教学默认禁用工具及自动 handoff；模型若产生未授权调用，执行边界也必须拒绝。
- LangGraph 保留已有编排职责，普通 Workspace 不启用教学专属完成步骤。
- 不自动把教学进度或模型猜测写入 Agent 长期记忆；课程正文也不能绕过系统权限。

### 已实现的内部请求准备

TeachingService.prepare 接收内部 RuntimeRequest，不对客户端开放执行模式参数。
它按 client_id 复核教学状态与 Session、当前 Agent 身份及 Native runtime，拒绝非绑定 Agent 的目标覆盖；
解析当前课程/课节并核对已存脚本哈希。课程移除或脚本变更时拒绝准备，不自动升级。
完整课程正文连同服务端课节、脚本/状态版本和已提交轮数进入独立准备段，最多 8,000 字符；
超过预算直接拒绝，不截断可能包含输出契约的脚本。预算仅约束该课程段，不是全请求 token 上限。
首版发送整份课程正文并标明选定课节，不声称模型一定遵循教学策略；真实教学质量另行验收。

返回请求使用 mode=teaching，清空 handoff 候选，保留原请求的近期会话、记忆、RAG、模型等字段；
这些上下文仍由既有装配层负责作用域与各自预算。准备阶段不调用模型、不创建 Run/Message、不修改进度。
Native 在教学模式下不提供任何工具定义，并拒绝 Provider 返回的工具/委派调用；问候也保留教学指令。
LangGraph 同时拒绝手动目标转交及 Runtime 发出的转交请求，不执行目标 Agent。
普通 Workspace 默认 mode=workspace，保留现有工具/转交/问候行为。
RunExecutionService 已在创建 Run/用户消息之前调用教学准备；课程不可用、版本变化或非绑定 Native 目标会被提前拒绝。
教学时不装载其他 Agent 的运行上下文或 Workspace Agent Skills；保留绑定 Agent 的近期会话、记忆与 RAG，课程脚本单独注入。

### 已实现的联合解析与文本传输

TeachingTurn 是一个完整 JSON 对象。Native 内部教学模式缓冲最多 65,536 字符的原始输出（含 JSON 转义及空白），
超限立即拒绝；不逐字显示教学文本。先校验对象、schema_version、顶层字段及非空且最长 10,000 字符的 reply，
再验证 avatar；只有 avatar 非法时保留 reply，并整体回退 neutral/idle、强度和时长为 0，原因 invalid_avatar。
缺省/部分 avatar 使用契约默认值，不算降级；显式 null 或非法值才触发回退。
JSON 损坏、重复键、非标准 NaN/Infinity、额外顶层字段、非法回复或版本均失败，不提取“看似可用”的片段；不修补 Markdown 围栏或混合说明文字。

解析成功只产生一段 assistant_delta，内容为校验后的 reply；run_finished.payload.teaching 携带输出版本、
校验后的 avatar 与 fallback_reason，不包含回复副本或非法原始参数。可执行控制事件由执行服务在成功事务中以
`avatar_control` 持久发布（含确定性 `command_id` 与有效期）；Unity 播放与去重仍待实机验收。轮次进度由执行服务在成功事务中更新。
模型失败或校验失败时不转发缓冲内容，不发布成功终态；取消继续向上层传播。
若失败前已收到 Provider 信息，仍发出现有用量状态（有统计则 reported，否则 unavailable），不重试或增加第二次模型调用。
错误/降级只记录安全原因或错误类型，不记录原始 JSON 或 Pydantic 输入详情。
普通 Workspace 的既有逐段流式回复不受影响，教学增量结构化解析可以后续优化。

### 已实现的 WebSocket 桥接与会话守卫

先通过教学绑定 PUT 选择课程，再沿用 /api/v1/ws?client_id=... 的 send_message（session_id、content）；
不新增 WebSocket 协议或客户端可选 mode。服务端按绑定切换执行路径，回复以纯文本保存到 Message，
课程呈现元数据随完成事件持久化，同时写入独立呈现表并推进轮次进度。
同一应用进程的 SessionRunGuard 按 (client_id, session_id) 占用，忙碌时立即拒绝，不排队执行过时消息。
正式应用的所有 WS Session Run 共用该守卫，教学绑定 PUT 也使用它；跨连接冲突返回 session_busy，
同连接已有任务仍返回 run_in_progress，准备失败返回 not_found 或 teaching_conflict。
已绑定 Session 缺少课程目录或共享守卫时拒绝执行，不退回普通聊天；绑定 PUT 缺少共享守卫时返回 503。

成功、失败、取消与消费者提前关闭都会关闭内层图迭代器并释放守卫；断连时屏蔽外层反复取消，等待任务清理。
提交前消费者提前关闭会补记取消终态。取消打断数据库操作时先 rollback 再记录状态。已开始的成功提交会先等到数据库返回结果。
这是单进程、单事件循环的内存互斥，不是分布式锁或跨进程恢复；当前演示应使用单个 Server worker。
取消本地任务不保证已发出的厂商请求停止计费。HTTP 教学入口已使用同一执行服务及守卫。

### 已实现的 HTTP 教学桥接

POST /api/v1/avatar/chat 使用 X-Client-ID，JSON 仅包含 session_id 与 message；
去除首尾空白后两者必须非空，session_id 最长 36、message 最长 10,000 字符，拒绝额外字段。
响应包含 schema_version、session_id、run_id、reply、avatar、fallback_reason。
TeachingChatService 完整消费同一 RunExecutionService.stream，不直接调用 LLM、重复写 Message/Run 或再次占锁；
绑定要求在持有守卫时校验。只有消费完整执行流、得到成功事件及完整呈现结果后才返回 200，不返回部分回复。
模型 Usage 仍保存在 Run，可通过 /api/v1/usage/runs 按 run_id 对照查询，不在新响应中复制一份计费结构。

无绑定、资源不存在、跨 client 或课程不可用为 404；Session 忙碌、Native/版本冲突为 409；
输入非法为 422；依赖或 Runtime 不可用为 503；模型配置错误为 400、超时为 504、坏输出或 Provider 失败为 502；
未分类内部异常为脱敏的 500。错误不返回原始模型输出或厂商错误正文。失败 Run/已有用量按现有链保留，不额外重试。
HTTP 返回整轮结果，不传输实时进度；客户端关闭 HTTP 连接不承诺立即取消模型，需要实时状态/取消时使用 WS。
旧 /unity/chat 不变；Unity 可以开始对接新 HTTP 文本教学，但动作命令与真实场景仍需后续验收。

## 四、已固定的第一批契约

| 契约 | 当前字段与约束 |
| --- | --- |
| CourseSelection | course_id 默认 gojuon-en；lesson_id 默认 hiragana-vowels；instruction_language=en、target_language=ja；拒绝额外字段 |
| TeachingTurn | schema_version=1；非空 reply，最长 10,000 字符；avatar 默认中性控制 |
| AvatarControl | 沿用 AvatarCommand 的 expression/action；intensity 为有限数值且在 [0,1]；duration_ms 为整数且在 [0,60000]；拒绝额外字段 |
| SynthesizedSpeech | 将来语音合成端口返回的音频字节及 media_type，仅内部数据类型 |
| 可选模块协议 | ASR transcribe、TTS synthesize、EmotionAnalyzer analyze；显式传入语言，无具体实现 |

表达沿用 neutral/happy/sad/angry/relaxed/surprised，动作沿用 idle/nod/wave。
实际教学可使用较小集合，例如 neutral、happy 和轻微 nod；这是教师呈现建议，不是学生情绪识别。
强度不代表 PAD/VAD 的第三维；不要求首版输出 valence/arousal 或 confidence 推测。

模型输出示例（课程脚本中同样保留）：

    {"schema_version":1,"reply":"That's right! い is i. Which character is u?","avatar":{"expression":"happy","action":"nod","intensity":0.35,"duration_ms":800}}

语音/独立情绪模块未来通过依赖注入可选接入，默认不注册、不调用，不要求 API Key。
独立情绪接口可返回现有 EmotionState，再由策略决定是否采用；不得直接驱动任意客户端代码。
本阶段不为这些接口增加额外模型请求、音频存储或服务依赖。

## 五、资源与接口

复用现有 Agent、Session、Message、Run、RunEvent；所有持久资源按 client_id 与 ID 过滤。

- 已实现 GET /api/v1/avatar/courses：返回允许课程及课节的安全元数据，不返回脚本正文、内部元数据或服务器绝对路径。
- 已实现 GET/PUT /api/v1/avatar/sessions/{session_id}/teaching：读取或首次绑定 course_id/lesson_id；PUT 空对象使用默认元音课节，课程版本由服务端决定。
- 已实现 POST /api/v1/avatar/chat：针对已绑定的 Native Session 执行文本教学，返回 reply、run_id 与校验后的呈现结果。
- 已实现复用 /api/v1/ws?client_id=...：依据 Session 配置进入教学链，避免重复流式服务。
- 已实现 POST /api/v1/avatar/preview：只验证和映射表情建议并返回预览控制载荷（非法建议回退中性），无模型调用或会话修改。
- 已实现 GET /api/v1/avatar/runs/{run_id}/presentation：按 client_id 与 run_id 查询已保存的呈现结果及对应 command_id。

REST 沿用 X-Client-ID，WebSocket 沿用现有作用域，仍不是正式认证；课程列表是共享的管理员公开元数据。
无配置、资源不存在、跨客户端访问或课程/课节不可用返回 404；非 Native 绑定返回 409；非法输入返回 422。
相同课程/课节/哈希的重复 PUT 不重置进度、版本或时间；更换课节或脚本哈希返回 409，待定义切课和版本迁移规则后再开放。
课程目录移除后仍可 GET 已存配置供审计，但 PUT 必须重新通过目录校验；这不代表旧脚本仍可执行。
旧 POST /api/v1/unity/chat 继续兼容；后续 Unity 客户端明确迁移到新链，不自动改变旧 neutral/idle 行为。

已新增 teaching_session_states 教学 Session 扩展表，session_id 同时作为主键和外键，
每个对话最多一份配置。completed_turns 初始为 0，只表示已提交教学轮数，不表示掌握程度；
state_version 初始为 1。每轮成功提交时核对生成回复时的绑定与状态版本，并将轮次和状态版本各加一。
course_version 保存绑定时脚本 SHA256，不归档正文；绑定和每次 HTTP/WS 教学执行前均校验课程/Native 与脚本版本。
Repository 只 flush，Service 提交/回滚并记录提交成功日志；主键冲突映射为 409，客户端可重试。
`teaching_presentations` 保存课程、课节与脚本版本、输出版本、校验后的控制和降级原因。以 run_id 关联已有回复、Usage 和耗时。
课程内容只读，教学对话不通过工具修改服务器脚本。

## 六、运行与验收规则

- **语言与教学质量**：脚本和系统指令约束英语讲解；仍允许展示日语字符和罗马字。
  语言字段的校验不等于保证自然语言输出合格，实际模型质量需单独验收。
- **联合生成**：回复与表情来自同一次 LLM 调用，Usage 使用现有 Provider 报告，不存在默认第二次情绪计费。
- **解析与降级**：先验证可用 reply；只有 avatar 非法时保留回复并回退中性，记录原因。
  整体 JSON 损坏、reply 缺失/空白或生成失败则失败，不伪造教学回答。Native 解析已接入教学 HTTP 与 WebSocket。
- **终态（批次 8）**：教学回复、呈现结果、轮次进度、Run 成功状态和唯一的 run_finished 事件在同一事务提交。提交成功后才对外发布终态。
- **取消与并发**：同教学 Session 的 HTTP/WS 共用活跃 Run 守卫。提交前取消或提交失败会回滚本轮教学结果。取消发生在提交期间时，以数据库提交结果为准。断连后可重放已提交的成功事件。进度更新须校验状态版本。
- **补发与动作（批次 9）**：已实现 `avatar_control` 持久扩展事件，携带确定性 `command_id`（`avatar:{run_id}`）、`issued_at`、`expires_at` 与 `expired_action_policy=drop`。
  事件重放保留原始时间戳以恢复状态展示，不应再次播放过期的一次性动作；Unity 端实现仍需实机验证。
- **数据与权限**：课件、用户回答和模型建议不能扩大权限；不记录隐藏思维链、密钥或完整敏感内容到普通日志。
- **可追溯**：记录课程/课节/脚本与输出版本、模型、Usage 状态、耗时及降级来源。
  工程测试、真实模型教学效果和 Unity 呈现验收分别报告。

## 七、开发批次

每批约 100 行功能代码；测试、重复声明、注释与文档不计入。必要时继续拆分，不设固定日期。
每批必要测试、后端完整 unittest 和 Review 后再进行下一批；以下不是一次性实现清单。

| 批次 | 完整改动 | 主要目录 | 验收 |
| --- | --- | --- | --- |
| 1（已实现） | 课程种子、课程/回复/表情契约、可选模块端口 | courses/、schemas/、adapters/avatar/ | 真实脚本可解析、示例契约一致、参数校验、旧契约兼容 |
| 2（已实现） | CourseCatalog 与课节发现、根目录配置 | services/courses.py、core/settings.py | 允许目录、语言/课节、大小、版本、逃逸拒绝 |
| 3（已实现） | 教学会话扩展模型、迁移、Repository | models/、migrations/、repositories/ | client 隔离、Session 关联、课程版本、进度默认值及事务回滚 |
| 4（已实现） | 课程查询与首次教学绑定 REST | services/teaching.py、api/ | 课程真实存在、Native 绑定、跨客户端拒绝、幂等与冲突；切课/升级后置 |
| 5（已实现） | 内部教学请求准备、脚本上下文与权限约束 | services/teaching.py、adapters/agent/、orchestration/ | 课程预算/版本、保留记忆/RAG、禁止工具/handoff、Workspace 回归；公开执行桥接后置 |
| 6（已实现） | 联合输出解析、纯文本提取及表情回退 | services/teaching_output.py、adapters/agent/native.py | 不外泄原始 JSON；非法表情回退、坏回复失败、缓冲上限与已有 Usage 保留 |
| 7A（已实现） | WS 教学桥接与共享 Session 守卫 | services/run_execution.py、services/session_run_guard.py、api/ | 多轮、绑定自动选择、跨连接/绑定冲突、提前校验、取消/断连清理 |
| 7B（已实现） | HTTP Native 桥接 | schemas/、services/teaching_chat.py、api/routes/teaching.py | 复用 WS 执行链与同一守卫、HTTP/WS 双向冲突、消息/Run、脱敏错误；阶段 A 工程链 |
| 8（已实现） | 呈现存储与教学成功事务 | models/、migrations/、repositories/、services/ | 每个 run_id 一份呈现和一次轮次递增，记录课程版本，校验状态版本，覆盖提交失败和取消 |
| 9（已实现） | Avatar 事件、查询与 JSON 预览 | schemas/avatar.py、schemas/run_stream.py、services/run_event.py、services/run_execution.py、api/ | 字段、有效期限、持久补发、去重契约与无副作用预览 |
| 10（已实现） | 客户端事件兼容与后端流式整合 | web/src/、server/app/services/ | 教学仅显示 reply、兼容 `avatar_control`、Windows 断连竞态修复、普通聊天不变；阶段 B |
| 11（已实现） | 错误、取消、断连、用量专项回归 | tests/test_teaching_regression.py、services/run_execution.py | 完整终态、回滚加固、无重复计费/状态/动作、端口未启用无影响 |
| 12（已实现） | Windows 端到端教学演示与协议交付 | server/scripts/demo_teaching.py、server/docs/api.md、tests/ | 离线/实机多轮演示、呈现/预览/Usage 对照、协议与边界文档；阶段 C |

语音和独立情绪 Provider 不在批次 10–12 中实现；闭环完成后按 [研究计划](research_plan.md) 分批推进独立文本情绪模型（如 EmoBERTa 候选）与情感教学策略对照。
批次 10 如有前后端变化，拆成可独立 Review 的子批次。

### Unity 同步开发与联调入口

Unity 已有 VRM 加载、教室、Provider/Model 设置和聊天 UI，无需重做这些界面；当前仍使用旧 `/unity/chat`。
在 Windows 环境下与后端批次 10–12 同步分批实现：

1. 新教学 API Client/DTO：沿用 `X-Client-ID`，创建或复用自己的 Native Agent/Session，查询并绑定课程，再调用 `/avatar/chat`。
   现有任意字符串 `unity-demo` 与旧 ChatResponse（`request_id`/`emotion`）不能直接用于新协议；新响应使用 `run_id`/`avatar`/`fallback_reason`。
2. 先完成文本教学与错误反馈，再将语义控制映射到模型实际支持的 VRM 表情；缺失通道回退中性。
   平滑切换和回中性由客户端呈现层承担，不让模型直接输出任意骨骼路径或 Unity 代码。
3. 点头等有限动作增加停止/销毁清理；骨骼局部旋转基于初始姿态，明确坐标和 UniVRM 更新顺序，避免重复动作叠加。
4. 接入后端已实现的 WebSocket `avatar_control` 事件与实时状态/取消；按 `command_id` 去重并遵循 `expires_at` / `expired_action_policy=drop`，补发用于审计，过期动作不重播。
   HTTP 返回前关闭连接目前不保证取消模型，不将其当成已实现的取消协议。
5. 在文本与播放闭环通过后，按 [研究计划](research_plan.md) 增加中性/规则/LLM/自适应（独立情绪+策略）条件和固定材料评估。

Workspace 同步增加课程选择和呈现调试，研究配置与脱敏导出后续成批实现，详细优先级见 [路线图](internship_agent_workspace_plan.md)。

## 八、验收环境与后置范围

[Server README](../../server/README.md) 维护命令：Windows 主开发环境使用 `.venv/Scripts/python.exe` 并设置 `$env:PYTHONUTF8 = "1"`（Mac 仍兼容 `.venv/bin/python`）；启动前迁移，每批跑后端完整 unittest。
Mock/可控模型可验证管线，不证明英语教学内容或真实模型的准确性。

后端案例包括元音入门、正确回答、错误回答重试、请求提示/复习/暂停、拒绝已绑定会话切课、
课程文件变更的版本冲突、跨 client 拒绝、非法模型 JSON/表情、取消和事件补发。
真实模型配置可用后，用固定对话检查英语讲解、假名/罗马字、一次一问、反馈质量，以及表情动作是否适合当前教学目的。

后端测试不能替代 Unity 实机验收；Unity 编译、场景绑定、UniVRM API、实际表情权重、动画去重与停止、
骨骼坐标、插值与自然度均须在 Windows Unity Editor 中单独验收。语音/音画同步继续后置；
用户研究和独立情绪模型选择见研究计划，不以模型表情参数代替学生情绪测量。
