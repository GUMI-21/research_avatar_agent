# Personal Agent Workspace 路线图

## 当前目标

本文维护 Workspace 复用基线与并行优化；当前开发主线聚焦修士研究项目 [Avatar 计划](avatar_integration_plan.md)：
在 Windows 环境下与 Unity/VRM 同步开发联调，使用本地 `courses/` Skill 脚本，以英语进行日语五十音文本教学，校验教学模型的表情建议。
语音与独立情绪模块先保留接口，完成基础文本与 Unity 播放闭环后再按 [研究计划](research_plan.md) 推进情感策略实验。

按当前研究优先节奏，Workspace（`web/`）优先支撑教学 Avatar 的监控、研究配置、调试与评估；日常功能作为次线按需补充，兼顾求职项目展示。
以下 Native Agent 工具链继续保留并回归：

> 自然语言任务 → 模型选择工具（内置或 MCP，可由 Skill 指导）→ 必要时审批 →
> 执行文件、浏览器、邮件或日程操作 → 返回结果 → 前端展示完整审计记录。

当前收尾范围为现有 Workspace 工程基线：运行、审批、取消、重连、工具审计及跨平台验证。
邮件、日程工具与 Skill 已接入；Google 真实账号联调按当前安排后置，云模型自主选择工具也仍待真实 Key 验证。
以 Python Agent 生态和清晰的服务端边界展示工程能力，Go 后端经验作为补充。
Avatar 已接通课程发现、Native 会话绑定、同轮回复与表情校验、共享执行链的 HTTP/WebSocket 教学，以及 `avatar_control` 持久事件、呈现查询和 JSON 预览。旧 Unity 接口仍使用原有 ChatService。
教学控制前端（含后续规划的课程脚本编写/管理、教学运行监控与事件审计）直接复合在当前 Personal Agent Workspace（`web/`）中，不另建独立前端；3D 呈现与实机动画播放由 Unity 客户端承担。
Web 尚无课程选择、呈现调试及实验条件界面，不把既有 Run 面板视为已完成研究工作台。

## 已实现基线

| 能力 | 当前实现 |
| --- | --- |
| Workspace | Agent、用户、Session、消息、Provider/Model 设置与持久化，按 `client_id` 隔离 |
| Native Runtime | OpenAI、Gemini、DeepSeek 的流式工具选择与多轮执行，短期上下文与可管理的长期记忆；Mock 仅固定回显 |
| 编排 | LangGraph 状态图、手动及自动 handoff，最多两次转交并拒绝循环 |
| Web | 真实 REST/WebSocket 流程，取消、重连与持久事件补发 |
| Codex | CLI 纯代理 Adapter，隔离的 thread 绑定、项目目录约束、事件和 Usage 归一化 |
| 工具与审批 | 文件列表、UTF-8 读取、Markdown 写入，工具风险分级及批准/拒绝后的继续执行 |
| MCP | 工具发现、schema 校验、stdio/Streamable HTTP，Playwright 接入与 URL 域名过滤 |
| Google OAuth | state/PKCE 授权、refresh token 加密存储、连接状态和远程撤销 |
| Google 工具 | 自动刷新 access token，Gmail/Calendar 读写工具经 Registry 审批执行 |
| Skills | 发现 `SKILL.md`、按 Agent 启用、Native 上下文注入、Run 版本记录和前端设置 |
| Demo mode | 可配置地禁用本地与外部写入风险工具，并在前端提示 |
| 可观测性 | Run、工具事件、Provider/Model、Token、估算费用、耗时和错误展示 |
| 文本 RAG | Markdown 增量索引、FTS5 与向量混合检索、引用、Agent 知识库绑定及上下文注入 |

## 当前架构

```text
React / TypeScript / Vite
  ├─ REST：Agent、Session、Memory、Knowledge、配置、Usage
  └─ WebSocket：流式回复、handoff、工具、审批、取消与事件重放
        ↓
FastAPI → Services → Repositories → SQLite
  └─ RunExecutionService / LangGraph
       ├─ Native Runtime → LLM adapters
       │    ├─ 短期上下文、长期记忆、RAG
       │    └─ Tool Registry → 文件工具 / MCP / Gmail / Calendar
       └─ Codex CLI Adapter → 外部 thread
Google OAuth → 按 client_id 加密保存凭据 → 共用 API Client
```

FastAPI 管服务边界；LangGraph 管 Run 状态转移，不接管 API、数据库或子进程生命周期。
Native Agent 无需 Codex/Claude 即可运行。Codex 只接收本轮任务，工具、代码上下文与压缩由
外部 thread 管理；ACP/Claude 属于后续可选扩展。

REST 管资源，WebSocket 传递 AG-UI-compatible 运行事件与项目扩展。持久查询必须包含
`client_id`；本地用户名与 `X-Client-ID` 是数据作用域，不是认证。当前面向个位数本地客户端，
不引入 Redis、队列或分布式服务。

## 已知边界

- LangGraph checkpoint 与待审批状态保存在进程内；事件重放不等于跨进程继续执行。
- OpenAI、Gemini、DeepSeek 已接入工具 schema 和调用解析；真实账号端到端验证仍待完成。Mock 不具备模型工具选择能力。
- Native 文件工具继承 Server 系统权限，并未限制在知识库或 Codex 允许目录中。
- MCP 域名过滤检查工具 URL 参数，不覆盖重定向和所有子资源；空列表不启用过滤。
- Google 工具和 Skill 已实现，但尚未使用授权测试账号完成真实外部链路验收。
- 向量存于 SQLite 并做精确余弦检索；未接入 Qdrant，也未配置 WAL。
- Demo mode 已限制标记为写入风险的工具；目录沙箱、服务重启后的继续执行及完整外部异常路径验收仍待完成。
  WebSocket 自动重连与持久事件补发已有实现和测试；断连会取消当前 Run。Token/费用缺失应如实标记，
  估算费用不代表账单；审计不能包含凭据、完整敏感正文或隐藏思维链。

## 后续优先级

研究协同范围见 [研究计划](research_plan.md)，工具权限与验收继续由 [Tool/MCP/Skill 计划](tool_mcp_skill_plan.md) 维护。

| 优先级 | 计划改动 | 验收与依赖 |
| --- | --- | --- |
| P0：研究监控与配置 | 兼容 `avatar_control` 事件、课程/课节选择、Native Session 绑定与版本/冲突提示 | 复用已实现 REST/WS；教学路径禁用工具/handoff，普通聊天不受影响 |
| P0：研究调试 | Run 回复、校验后表情、降级原因、课程版本、呈现查询/预览与 Usage/耗时对照 | 直接复用后端已实现的呈现查询与 `/avatar/preview`，不重复调用模型 |
| P1：实验支撑 | 中性/规则/LLM/自适应条件配置、固定样例回放、最小脱敏导出；后续按需复合课程脚本编辑 UI | 条件和版本需持久化；事件重放不等于 Unity 动作重播，不导出隐藏思维链/凭据 |
| P2：日常与求职 | 按实际使用需求优化笔记/RAG 引用、同步状态，再考虑任务/日程联动 | 每批给出具体使用案例；复用现有工具/审批，分别报告真实账号验收状态 |

以上均为待开发方向，新界面和实验导出尚未实现。先形成研究闭环，再从实际工作流选择完整小功能。
现有运行、审批、取消、重连与审计必须回归，参考 [演示与交接说明](workspace_demo.md)。
Google 真实账号联调及云模型自主工具选择验收继续后置，不标记为已验收；不新增泛化管理平台。

这是剩余验收方向，不是固定批次数或工期承诺。按约 100 行功能代码拆分实现，
后端与前端可分别成批；每批测试并 Review。

## 保留与后置

文本 RAG 保持现状：按 Markdown 标题及行切块，保存引用行号与内容哈希；使用本地 FastEmbed
多语言 MiniLM，FTS5 与向量结果经 RRF 融合。上下文有字符预算，无 Embedding Client 时回退关键词。
图片引用已解析，但持久资产关系和安全预览未完成。

真实 Vault 评测、模型升级、OCR、图片关系、Qdrant、完整 Context Inspector、Usage 趋势图、
ACP/Claude 和复杂并行委派均不阻塞当前工具链。研究方向见 [研究计划](research_plan.md)。

## 里程碑验收

- 能按 [Server README](../../server/README.md) 与 [Web README](../../web/README.md) 在新环境启动。
- Native Agent 独立完成工具选择、审批、调用、结果回填及回答；外部写入在批准前无副作用。
- 拒绝、超时、撤销授权和 MCP 断连均能结束或恢复 Run，并在前端显示可理解的错误。
- 资源 ID 不能绕过 client 作用域；Google 凭据与结果也保持隔离。
- 同一会话能演示 handoff，并查看工具、审批、模型、Token、费用状态和耗时。
- 后端全量测试、前端测试/类型检查/构建通过；具备可重复的两分钟演示。
- 项目亮点、取舍和简历描述在收口阶段整理；面试问答仅在明确请求时新增。
