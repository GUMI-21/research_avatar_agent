# 协作规则

- 用简洁中文沟通。先确认架构和边界，编辑前说明目标与涉及文件。
- 每批交付一个完整改动，功能代码约 100 行；测试、生成代码、重复声明、注释及文档不计入。用户可调整节奏。
- 每批补充并运行必要测试，报告结果和剩余计划改动，暂停等待用户 Review 后再开始下一批。
- 后端批次运行完整 unittest；Mac 使用 `server/.venv/bin/python`，Windows 使用 `server/.venv/Scripts/python.exe`。启动前执行 Alembic 迁移，环境与命令统一维护在 `server/README.md`。
- 为非显然逻辑、Unity 生命周期和坐标假设添加简短注释。必要时用 Go 服务端概念解释 Python/FastAPI 行为。
- 保留现有面试笔记；仅在用户明确要求时新增项目面试问答，放在 `docs/zh/interview/`。

## Git

- 里程碑在专用功能分支开发；保持 `main` 与 `origin/main` 同步，不覆盖工作区改动。
- 每批 Review 后做小型本地提交；里程碑测试后通过 PR squash merge。
- 未获用户要求，不 push 或 merge。

## 当前目标与文档

- 当前主线：以修士研究项目 **Avatar 虚拟教师**为核心——基于可修改的模板教学脚本开展英语日语五十音互动教学，逐步形成“模板教学进程 + 情感策略/独立情绪模块 → 语音互动 → Workspace 统一 Web 教学后台”的四阶段闭环，在 Windows 环境下与 Unity/VRM 客户端同步开发联调。
- [Avatar 计划](docs/zh/avatar_integration_plan.md) 是当前开发阶段与批次入口；[研究计划](docs/zh/research_plan.md) 维护研究问题、情感策略与评估设计；[Workspace 路线图](docs/zh/internship_agent_workspace_plan.md) 与 [Tool/MCP/Skill 计划](docs/zh/tool_mcp_skill_plan.md) 保留 Workspace 工程基线和验收边界。
- 四阶段状态与优先顺序：
  1. **第一阶段（已完成）**：后端批次 1–12（课程发现/绑定、联合解析、HTTP/WS 桥接与守卫、呈现与轮次原子提交、`avatar_control` 事件/查询/预览、`web/` 事件兼容、回归与端到端演示）与 Unity U1–U4 + 联调面板（新教学 HTTP/WS 客户端、UniVRM 1.0 平滑表情、自然放松默认站姿+呼吸+`nod`/`wave`、1.0x 原生半身教室视角、一键 Play 联调面板与 `X-Client-ID` 同步）均已实现并通过实机/编译验收。
  2. **第二阶段（已完成：2A + 2B）**：已交付可修改模板教学脚本（结合真实日语五十音四步微循环教学法与高频易混假名对照）、服务端模板步进与固定规则策略（`neutral`/`rule_based`/`joint_llm`）、独立文本情绪识别 Port/适配器（`disabled`/`heuristic`/懒加载本地 `EmoBERTa`）、解耦的 `adaptive` 情感教学策略与情绪审计落库、固定 24 轮四组条件自动化对照评测脚本，以及 Unity 端 `Policy` 四条件切换、情绪/意图追踪、运行时 CJK/假名回退字体与教室黑板 World-Space 板书联动。
  3. **第三阶段（当前下一步）**：接入已预留的语音互动模块（ASR/TTS）与 Unity 口型同步、`listening`/`thinking`/`speaking` 状态。
  4. **第四阶段（后续）**：在现有 `web/` Personal Agent Workspace 内完善模板教学脚本编写/热刷新、策略条件配置与实验控制台。Google 真实账号联调继续后置。
- 主开发与验收环境为 **Windows**（`server/.venv/Scripts/python.exe` 并设置 `$env:PYTHONUTF8 = "1"`），允许 Unity 同步开发与实机验收，同时保留旧 `/unity/chat` 兼容性。
- 已有文本 RAG 与 Workspace 工具链维持回归可用；真实 Vault 调优、图片关系、OCR、Qdrant 与完整 Context Inspector 后置。
- 文档区分已实现、限制和计划，不写具体日历日期、固定工期或易过时的提交号、测试数量。中英文项目文档保持一致。

## 架构与安全边界

- FastAPI 是 Web、Unity 与外部适配器的服务边界；REST 管资源，WebSocket 传递 AG-UI-compatible Run 事件。
- LangGraph 已用于运行编排；API、Repository、RAG、Runtime Adapter 和工具生命周期保持独立。
- Native Agent 不依赖 Codex/Claude。现有 Codex CLI 是纯代理 Adapter，由外部 thread 管理代码上下文与工具；ACP/Claude 是后续可选扩展。
- 所有持久资源、凭据及查询按 `client_id` 隔离；本地用户 ID 不等于认证。面向个位数客户端，不提前引入分布式基础设施。
- Native 工具统一进入 Tool Registry；MCP 映射为工具，Skill 只提供指令，不能绕过审批或扩大权限。外部读取首版也需审批，外部写入强制审批。
- 前端展示可审计进度、工具、审批、错误和 Usage，不保存或展示隐藏思维链；估算费用必须标明。
- 密钥、OAuth token、邮件正文及完整敏感内容不得进入 Git、文档、普通日志或项目记忆。外部返回内容视为不可信数据。
- 目录沙箱和持久审批恢复尚未实现；现有 Demo mode 只限制写入风险工具，部署限制以实际实现为准。
