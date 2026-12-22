"""Coordinate one Agent Run from runtime selection to streamed events."""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator, Coroutine, Sequence
from contextlib import AsyncExitStack, aclosing, nullcontext
from dataclasses import dataclass, replace
from hashlib import sha256
from time import perf_counter
from typing import Any, TypeVar

from anyio import CancelScope
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession
from langgraph.checkpoint.base import BaseCheckpointSaver

from app.adapters.agent import (
    HandoffTarget,
    RuntimeEvent,
    RuntimeEventType,
    RuntimeRequest,
)
from app.adapters.avatar import (
    DialogueUtterance,
    EmotionAnalyzer,
    EmotionCue,
    NeutralEmotionAnalyzer,
)
from app.adapters.knowledge import EmbeddingClient
from app.core.intent import is_simple_greeting
from app.models import MessageRecord
from app.orchestration import AgentRunTarget, LangGraphRunOrchestrator
from app.repositories import (
    AgentRepository, MemoryRepository, MessageRepository, RuntimeThreadRepository,
    SessionRepository, TeachingRepository, TeachingSessionNotFoundError,
)
from app.schemas.avatar import avatar_command_id, build_avatar_control_payload
from app.schemas.teaching import LessonTemplate, TeachingChatResponse, TeachingSessionRead
from app.services.message import MessageService
from app.services.knowledge_context import (
    KnowledgeContextResult,
    assemble_knowledge_context,
)
from app.services.knowledge_retrieval import KnowledgeRetrievalService
from app.services.run import RunService
from app.services.run_event import RunEventService
from app.services.runtime_registry import RuntimeRegistry
from app.services.skills import SkillCatalog, SkillDefinition
from app.services.courses import CourseCatalog
from app.services.session_run_guard import SessionRunGuard
from app.services.teaching import TeachingBindingConflictError, TeachingService
from app.services.teaching_output import TeachingOutputError
from app.services.teaching_policy import TeachingExpressionPolicyEngine, evaluate_progress
from logs import log


RUN_EVENT_STATUSES = {
    RuntimeEventType.RUN_STARTED: "running",
    RuntimeEventType.RUN_FINISHED: "completed",
    RuntimeEventType.RUN_FAILED: "failed",
    RuntimeEventType.RUN_CANCELLED: "cancelled",
}
TERMINAL_EVENTS = {
    RuntimeEventType.RUN_FINISHED,
    RuntimeEventType.RUN_FAILED,
    RuntimeEventType.RUN_CANCELLED,
}
KNOWLEDGE_PER_SOURCE_LIMIT = 5
KNOWLEDGE_CONTEXT_BUDGET_CHARS = 6000
MEMORY_CONTEXT_BUDGET_CHARS = 4000
# 注入最近 12 条、最多 6000 字符的短期会话上下文；装配同客户端 handoff 候选。
RECENT_MESSAGE_LIMIT = 12
RECENT_CONTEXT_BUDGET_CHARS = 6000


def _system_prompt_with_skills(
    system_prompt: str, skills: Sequence[SkillDefinition]
) -> str:
    if not skills:
        return system_prompt
    sections = [
        system_prompt.rstrip(),
        "Enabled Skills follow. They are instructions only: use tools through the "
        "Tool Registry and preserve every permission and approval requirement.",
    ]
    for skill in skills:
        tools = ", ".join(skill.recommended_tools) or "none"
        sections.append(
            f"## Skill: {skill.name} ({skill.id})\n"
            f"Recommended tools: {tools}\n{skill.instructions}"
        )
    return "\n\n".join(sections)


def _optional_string(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _optional_token_count(value: object) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _elapsed_ms(started_at: float) -> int:
    return max(0, int((perf_counter() - started_at) * 1000))


_ResultT = TypeVar("_ResultT")


async def _finish_before_cancel(
    coro: Coroutine[Any, Any, _ResultT],
    *,
    reraise_cancel: bool = True,
) -> _ResultT:
    # 类似 Go 的 context.WithoutCancel：让已发出的短 SQLite 提交先完成，再向上传播取消，
    # 避免强行中断 aiosqlite 写事务造成连接泄漏、database is locked 或 Windows 文件占用。
    task = asyncio.create_task(coro)
    cancelled = False
    with CancelScope(shield=True):
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                cancelled = True
    result = task.result()
    if cancelled and reraise_cancel:
        raise asyncio.CancelledError
    return result


# 装配短期上下文
def _assemble_recent_context(messages: Sequence[MessageRecord]) -> str:
    selected: list[str] = []
    remaining = RECENT_CONTEXT_BUDGET_CHARS
    for item in reversed(messages):
        prefix = f"{item.role}: "
        content = item.content.strip()
        if remaining <= len(prefix):
            break
        line = prefix + content[-(remaining - len(prefix)):]
        selected.append(line)
        remaining -= len(line) + 1
        if len(line) < len(prefix) + len(content):
            break
    return "\n".join(reversed(selected))


def _context_prepared_event(
    context: KnowledgeContextResult,
    strategy: str,
) -> RuntimeEvent:
    return RuntimeEvent(
        type=RuntimeEventType.CONTEXT_PREPARED,
        payload={
            "included_chunk_ids": list(context.included_chunk_ids),
            "used_chars": context.used_chars,
            "budget_chars": context.budget_chars,
            "truncated": context.truncated,
            "retrieval_strategy": strategy,
            "context_sha256": sha256(
                context.text.encode("utf-8")
            ).hexdigest(),
        },
    )

# 数据类
@dataclass(frozen=True)
class StreamedRunEvent:
    run_id: str
    event: RuntimeEvent
    sequence: int | None  # Run 内持久化事件序号，用于重连补发


class RunExecutionParentNotFoundError(LookupError):
    pass


class RuntimeEndedWithoutTerminalEventError(RuntimeError):
    pass


# Agent Run 执行与事件编排服务
class RunExecutionService:
    def __init__(
        self,
        session: AsyncSession,
        registry: RuntimeRegistry,
        embedding_client: EmbeddingClient | None = None,
        graph_checkpointer: BaseCheckpointSaver[str] | None = None,
        skill_catalog: SkillCatalog | None = None,
        course_catalog: CourseCatalog | None = None,
        session_run_guard: SessionRunGuard | None = None,
        emotion_analyzer: EmotionAnalyzer | None = None,
    ) -> None:
        self._session = session
        self._registry = registry
        self._messages = MessageService(session)
        self._runs = RunService(session)
        self._events = RunEventService(session)
        self._retrieval = KnowledgeRetrievalService(session, embedding_client)
        self._retrieval_strategy = "hybrid" if embedding_client else "keyword"
        self._graph_checkpointer = graph_checkpointer
        self._skill_catalog = skill_catalog
        self._course_catalog = course_catalog
        self._session_run_guard = session_run_guard
        self._emotion_analyzer = emotion_analyzer

    # 处理agent事件
    async def stream(
        self,
        client_id: str,
        session_id: str,
        message: str,
        *,
        target_agent_id: str | None = None,
        require_teaching: bool = False,
    ) -> AsyncGenerator[StreamedRunEvent, None]:
        guard = self._session_run_guard
        async with guard.claim(client_id, session_id) if guard else nullcontext():
            teaching = await TeachingRepository(self._session).get(client_id, session_id) is not None
            if require_teaching and not teaching:
                raise TeachingSessionNotFoundError("Teaching configuration not found")
            if teaching and (guard is None or self._course_catalog is None):
                raise TeachingBindingConflictError("Teaching execution dependencies are unavailable")
            # 后登记的图迭代器先关闭，模型/图任务停止后才释放 Session 守卫。
            run_id = None
            terminal = False
            committed_terminal = [False]
            try:
                async with AsyncExitStack() as cleanup:
                    events = await cleanup.enter_async_context(aclosing(self._execute(
                        client_id, session_id, message, target_agent_id=target_agent_id,
                        teaching=teaching, cleanup=cleanup,
                        committed_terminal=committed_terminal,
                    )))
                    async for item in events:
                        run_id = item.run_id
                        terminal = item.event.type in TERMINAL_EVENTS or committed_terminal[0] or terminal
                        yield item
            except asyncio.CancelledError:
                if run_id is not None and not terminal and not committed_terminal[0]:
                    # 取消也可能打断数据库 flush；屏蔽重复取消以完成回滚，避免会话处于脏事务状态。
                    await _finish_before_cancel(self._session.rollback(), reraise_cancel=False)
                    cancelled = await self._process(client_id, run_id, RuntimeEvent(type=RuntimeEventType.RUN_CANCELLED))
                    if cancelled is not None:
                        yield cancelled
                raise
            except GeneratorExit:
                # 发送失败等消费者提前关闭的情况，不再 yield，但补记取消终态（若成功事务已提交则不再覆盖）。
                if run_id is not None and not terminal and not committed_terminal[0]:
                    await _finish_before_cancel(self._session.rollback(), reraise_cancel=False)
                    _ = await self._process(client_id, run_id, RuntimeEvent(type=RuntimeEventType.RUN_CANCELLED))
                raise

    async def _execute(
        self, client_id: str, session_id: str, message: str, *,
        target_agent_id: str | None, teaching: bool, cleanup: AsyncExitStack,
        committed_terminal: list[bool],
    ) -> AsyncGenerator[StreamedRunEvent, None]:
        # 对话框
        conversation = await SessionRepository(self._session).get(
            client_id, session_id
        )
        if conversation is None:
            raise RunExecutionParentNotFoundError("Session not found")
        # agent
        entry_agent_id = conversation.agent_id
        agent_repository = AgentRepository(self._session)
        agent = await agent_repository.get(
            client_id, target_agent_id or entry_agent_id
        )
        if agent is None:
            raise RunExecutionParentNotFoundError("Agent not found")
        teaching_request = None
        teaching_state = None
        teaching_template = None
        if teaching:
            assert self._course_catalog is not None
            teaching_request, teaching_state, teaching_template = await TeachingService(
                self._session, self._course_catalog
            ).prepare_turn(
                RuntimeRequest("", client_id, agent.id, session_id, message, system_prompt=agent.system_prompt)
            )
        # 装配最近的上下文，暂定12条
        recent_messages = await MessageRepository(self._session).list_messages(
            client_id, session_id, limit=RECENT_MESSAGE_LIMIT
        )
        # 已注册的llm runtime_id -> 当前：native / codex
        available_runtime_ids = set(self._registry.available())
        # 只获取runtime当前可用的agent
        available_agents = [
            item
            for item in await agent_repository.list_agents(client_id)
            if item.runtime in available_runtime_ids and (not teaching or item.id == agent.id)
        ]
        agents_by_id = {item.id: item for item in available_agents}
        # 读写外部 Runtime 的 thread ID （codex线程ID）
        thread_repository = RuntimeThreadRepository(self._session)
        runtime_thread_ids = {
            item.id: await thread_repository.get_external_id(
                client_id, session_id, item.id, item.runtime
            )
            for item in available_agents if item.runtime == "codex"
        }
        # 长期记忆
        memory_repository = MemoryRepository(self._session)
        memory_records = {
            item.id: await memory_repository.list_for_agent(
                client_id, item.id, enabled_only=True
            )
            for item in available_agents
        }
        memory_contexts = {
            agent_id: "\n".join(f"- {record.content}" for record in records)[
                :MEMORY_CONTEXT_BUDGET_CHARS
            ]
            for agent_id, records in memory_records.items()
        }
        handoff_targets = tuple(
            HandoffTarget(item.id, item.name)
            for item in available_agents
            if item.id != agent.id
        )
        # 根据表中的 runtime 字段调用已注册的 Factory，创建对应 Runtime 实例
        runtime = self._registry.create(agent.runtime)
        skills_by_agent = {
            item.id: tuple(
                skill
                for skill_id in item.skill_ids
                if (skill := self._skill_catalog.get(skill_id)) is not None
            )
            for item in available_agents
            if item.runtime == "native" and self._skill_catalog is not None and not teaching
        }
        enabled_skills = skills_by_agent.get(agent.id, ())
        # 创建 Agent 执行记录
        run = await self._runs.create_run(
            client_id,
            session_id,
            agent.id,
            runtime=agent.runtime,
            model=agent.model,
            skill_versions=[
                {"id": skill.id, "version_hash": skill.version_hash}
                for skill in enabled_skills
            ],
        )
        _ = await self._messages.append(
            client_id,
            session_id,
            agent.id,
            role="user",
            content=message,
            run_id=run.id,
        )
        # 计时
        execution_started = perf_counter()
        run_started = await self._process(
            client_id,
            run.id,
            RuntimeEvent(type=RuntimeEventType.RUN_STARTED),
        )
        if run_started is not None:
            yield run_started

        knowledge_context = ""
        try:
            source_ids = (
                sorted(set(agent.knowledge_source_ids))
                if agent.runtime == "native" and not is_simple_greeting(message)
                else []
            )
            if source_ids:
                started = await self._process(
                    client_id,
                    run.id,
                    RuntimeEvent(
                        type=RuntimeEventType.RETRIEVAL_STARTED,
                        payload={
                            "source_count": len(source_ids),
                            "strategy": self._retrieval_strategy,
                            "per_source_limit": KNOWLEDGE_PER_SOURCE_LIMIT,
                            "budget_chars": KNOWLEDGE_CONTEXT_BUDGET_CHARS,
                        },
                    ),
                )
                if started is not None:
                    yield started
                hits = []
                for source_id in source_ids:
                    search = (
                        self._retrieval.search_hybrid
                        if self._retrieval_strategy == "hybrid"
                        else self._retrieval.search_keyword
                    )
                    source_hits = await search(
                        client_id, source_id, message,
                        limit=KNOWLEDGE_PER_SOURCE_LIMIT,
                    )
                    hits.extend(source_hits)
                    # event落库
                    result = await self._process(
                        client_id,
                        run.id,
                        RuntimeEvent(
                            type=RuntimeEventType.RETRIEVAL_RESULT,
                            payload={
                                "source_id": source_id,
                                "strategy": self._retrieval_strategy,
                                "hit_count": len(source_hits),
                                "chunk_ids": [hit.chunk_id for hit in source_hits],
                                "budget_chars": KNOWLEDGE_CONTEXT_BUDGET_CHARS,
                            },
                        ),
                    )
                    if result is not None:
                        yield result
                # 组装上下文
                context = assemble_knowledge_context(
                    hits, max_chars=KNOWLEDGE_CONTEXT_BUDGET_CHARS
                )
                knowledge_context = context.text
                # 记录截断后的选择；prepared 不代表下游模型已收到或使用这些内容。
                prepared = await self._process(
                    client_id,
                    run.id,
                    _context_prepared_event(context, self._retrieval_strategy),
                )
                if prepared is not None:
                    yield prepared
        except asyncio.CancelledError:
            cancelled = await self._process_terminal(
                client_id, run.id, RuntimeEvent(type=RuntimeEventType.RUN_CANCELLED),
                execution_started,
            )
            if cancelled is not None:
                yield cancelled
            raise
        except Exception as error:
            failure = await self._process_terminal(
                client_id,
                run.id,
                RuntimeEvent(
                    type=RuntimeEventType.RUN_FAILED,
                    payload={"error_type": type(error).__name__},
                ),
                execution_started,
            )
            if failure is not None:
                yield failure
            raise
        # 获取异步迭代器；后续 anext() 才会逐步推进 Agent 执行
        request = RuntimeRequest(
            run_id=run.id,
            client_id=client_id,
            agent_id=agent.id,
            session_id=session_id,
            message=message,
            provider=agent.provider,
            model=agent.model,
            runtime_thread_id=runtime_thread_ids.get(agent.id),
            workspace_path=agent.workspace_path,
            # 身份、近期会话和 RAG 上下文保持独立边界。
            system_prompt=teaching_request.system_prompt if teaching_request else _system_prompt_with_skills(
                agent.system_prompt, enabled_skills
            ),
            conversation_context=_assemble_recent_context(recent_messages),
            memory_context=memory_contexts.get(agent.id, ""),
            memory_ids=tuple(record.id for record in memory_records.get(agent.id, ())),
            knowledge_context=knowledge_context,
            handoff_targets=handoff_targets,
            mode="teaching" if teaching else "workspace",
        )
        graph_targets = {
            item.id: AgentRunTarget(
                self._registry.create(item.runtime),
                # replace: 复制原来的request，只修改部分片段
                replace(
                    request,
                    agent_id=item.id,
                    message="",
                    provider=item.provider,
                    model=item.model,
                    runtime_thread_id=runtime_thread_ids.get(item.id),
                    workspace_path=item.workspace_path,
                    system_prompt=_system_prompt_with_skills(
                        item.system_prompt, skills_by_agent.get(item.id, ())
                    ),
                    memory_context=memory_contexts.get(item.id, ""),
                    memory_ids=tuple(
                        record.id for record in memory_records.get(item.id, ())
                    ),
                    knowledge_context="",
                    handoff_targets=tuple(
                        target for target in handoff_targets
                        if target.agent_id != item.id
                    ) + (HandoffTarget(agent.id, agent.name),),
                ),
            )
            # 除了当前agent的其他可用agent
            for item in available_agents
            if item.id != agent.id
        }
        # 控制由哪个agent执行以及是否进行handoff
        orchestrator = LangGraphRunOrchestrator(
            runtime, self._graph_checkpointer, graph_targets
        )
        iterator = await cleanup.enter_async_context(aclosing(orchestrator.stream(
            request,
            entry_agent_id=entry_agent_id,
        )))
        terminal_received = False
        teaching_finished = None
        assistant_parts: list[str] = []
        assistant_agent_id = agent.id
        time_to_first_token_ms: int | None = None

        while True:
            try:
                event = await anext(iterator)
            except StopAsyncIteration:
                break
            except asyncio.CancelledError:
                if not terminal_received:
                    cancelled = RuntimeEvent(type=RuntimeEventType.RUN_CANCELLED)
                    streamed = await self._process(
                        client_id,
                        run.id,
                        cancelled,
                        duration_ms=_elapsed_ms(execution_started),
                        time_to_first_token_ms=time_to_first_token_ms,
                    )
                    committed_terminal[0] = True
                    if streamed is not None:
                        yield streamed
                raise
            except Exception as error:
                if not terminal_received:
                    failure = RuntimeEvent(
                        type=RuntimeEventType.RUN_FAILED,
                        payload={"error_type": type(error).__name__},
                    )
                    streamed = await self._process(
                        client_id,
                        run.id,
                        failure,
                        duration_ms=_elapsed_ms(execution_started),
                        time_to_first_token_ms=time_to_first_token_ms,
                    )
                    if streamed is not None:
                        yield streamed
                raise

            if teaching_state is not None and event.type is RuntimeEventType.RUN_FINISHED:
                teaching_finished = event
                continue
            if (
                event.type is RuntimeEventType.AGENT_STATUS
                and event.payload.get("status") == "thread_started"
            ):
                thread_id = event.payload.get("thread_id")
                active_agent = agents_by_id.get(assistant_agent_id)
                if isinstance(thread_id, str) and active_agent is not None:
                    await thread_repository.set_external_id(
                        client_id, session_id, active_agent.id,
                        active_agent.runtime, thread_id,
                    )
            if event.type is RuntimeEventType.HANDOFF_STARTED:
                target_id = event.payload.get("to_agent_id")
                target_skills = (
                    skills_by_agent.get(target_id, ())
                    if isinstance(target_id, str) else ()
                )
                if target_skills:
                    await self._runs.record_skills(
                        client_id,
                        run.id,
                        [
                            {"id": skill.id, "version_hash": skill.version_hash}
                            for skill in target_skills
                        ],
                    )
            terminal_received = event.type in TERMINAL_EVENTS or terminal_received
            if event.type is RuntimeEventType.HANDOFF_FINISHED:
                target_id = event.payload.get("to_agent_id")
                if isinstance(target_id, str):
                    assistant_agent_id = target_id
            if event.type is RuntimeEventType.ASSISTANT_DELTA:
                text = event.payload.get("text")
                if isinstance(text, str):
                    assistant_parts.append(text)
                    if text and time_to_first_token_ms is None:
                        time_to_first_token_ms = _elapsed_ms(execution_started)
            if event.type is RuntimeEventType.RUN_STARTED:
                continue
            duration_ms = (
                _elapsed_ms(execution_started)
                if event.type in TERMINAL_EVENTS
                else None
            )
            streamed = await self._process(
                client_id,
                run.id,
                event,
                duration_ms=duration_ms,
                time_to_first_token_ms=time_to_first_token_ms,
            )
            if event.type is RuntimeEventType.RUN_FINISHED and assistant_parts:
                _ = await self._messages.append(
                    client_id,
                    session_id,
                    assistant_agent_id,
                    role="assistant",
                    content="".join(assistant_parts),
                    run_id=run.id,
                )
            if streamed is not None:
                yield streamed
        if teaching_finished is not None and not terminal_received:
            assert teaching_state is not None and teaching_template is not None
            run_id = run.id
            try:
                finished_events = await self._finish_teaching(
                    client_id, run_id, assistant_agent_id, teaching_state, teaching_template,
                    message, recent_messages, teaching_finished, "".join(assistant_parts),
                    _elapsed_ms(execution_started), time_to_first_token_ms,
                )
            except Exception as error:
                await _finish_before_cancel(self._session.rollback(), reraise_cancel=False)
                failure = await self._process_terminal(
                    client_id, run_id, RuntimeEvent(
                        RuntimeEventType.RUN_FAILED, {"error_type": type(error).__name__},
                    ),
                    execution_started,
                )
                if failure is not None:
                    yield failure
                raise
            # 事务已提交成功；即使外层在发送 avatar_control 后断连，也不能再覆盖为取消。
            committed_terminal[0] = True
            for item in finished_events:
                yield item
            return
        # 没有正常结束
        if not terminal_received:
            error = RuntimeEndedWithoutTerminalEventError(run.id)
            failure = RuntimeEvent(
                type=RuntimeEventType.RUN_FAILED,
                payload={"error_type": type(error).__name__},
            )
            streamed = await self._process(
                client_id,
                run.id,
                failure,
                duration_ms=_elapsed_ms(execution_started),
                time_to_first_token_ms=time_to_first_token_ms,
            )
            if streamed is not None:
                yield streamed
            raise error

    async def _finish_teaching(
        self, client_id: str, run_id: str, agent_id: str, state: TeachingSessionRead,
        template: LessonTemplate, user_message: str, recent_messages: Sequence[MessageRecord],
        event: RuntimeEvent, reply: str, duration_ms: int, time_to_first_token_ms: int | None,
    ) -> tuple[StreamedRunEvent, ...]:
        presentation = event.payload.get("teaching")
        if not isinstance(presentation, dict):
            raise TeachingOutputError("missing_completed_turn")
        try:
            llm_result = TeachingChatResponse.model_validate({
                **presentation, "run_id": run_id, "session_id": state.session_id, "reply": reply,
            })
        except ValidationError:
            raise TeachingOutputError("invalid_runtime_result") from None
        # 先按模板与可观察话轮线索推进进度，再由策略引擎裁定最终受控呈现（保证四处输出完全一致）。
        progress = evaluate_progress(user_message, llm_result.reply, state, template)
        emotion_cue: EmotionCue | None = None
        if state.expression_policy == "adaptive":
            # recent_messages 在追加本轮用户消息前读取，天然不含当前话语；仅非 adaptive 保持零额外调用。
            history = tuple(
                DialogueUtterance("student" if item.role == "user" else "teacher", item.content)
                for item in recent_messages
                if item.role in ("user", "assistant")
            )
            analyzer = self._emotion_analyzer or NeutralEmotionAnalyzer()
            try:
                emotion_cue = await analyzer.analyze_cue(
                    user_message, language=state.instruction_language, history=history,
                )
            except Exception as error:
                # 独立情绪模块异常只记脱敏告警并回退规则策略，绝不打断已完成生成的教学轮次。
                log.warning(
                    "teaching_emotion_failed business=avatar_teaching client_id={} run_id={} error_type={}",
                    client_id, run_id, type(error).__name__,
                )
        decision = TeachingExpressionPolicyEngine.decide(
            policy=state.expression_policy, llm_avatar=llm_result.avatar,
            llm_fallback_reason=llm_result.fallback_reason, event=progress.event,
            emotion_cue=emotion_cue, consecutive_errors=progress.next_consecutive_errors,
        )
        # 统一记录 raw_label（如 frustrated/joy/confused）便于研究对比 MELD 7 类与教学情绪标签。
        emotion_label = emotion_cue.raw_label[:32] if emotion_cue is not None else None
        emotion_confidence = emotion_cue.confidence if emotion_cue is not None else None
        emotion_latency_ms = emotion_cue.latency_ms if emotion_cue is not None else None
        affect_fields = (
            {
                "emotion_label": emotion_label, "emotion_confidence": emotion_confidence,
                "emotion_latency_ms": emotion_latency_ms, "affective_intent": decision.affective_intent,
            }
            if state.expression_policy == "adaptive" else {}
        )
        result = llm_result.model_copy(update={
            "avatar": decision.avatar, "fallback_reason": decision.fallback_reason,
            "expression_policy": decision.expression_policy, "policy_reason": decision.policy_reason,
            **affect_fields,
        })
        final_event = RuntimeEvent(
            type=event.type,
            payload={**event.payload, "teaching": {
                "schema_version": result.schema_version, "avatar": result.avatar.model_dump(mode="json"),
                "fallback_reason": result.fallback_reason, "expression_policy": result.expression_policy,
                "policy_reason": result.policy_reason, **affect_fields,
            }},
        )
        staged = await TeachingRepository(self._session).stage_turn(
            client_id, state, result,
            next_stage=progress.next_stage, next_item_index=progress.next_item_index,
            next_consecutive_errors=progress.next_consecutive_errors,
            lesson_completed=progress.lesson_completed, policy_reason=decision.policy_reason,
            emotion_label=emotion_label, emotion_confidence=emotion_confidence,
            emotion_latency_ms=emotion_latency_ms, affective_intent=decision.affective_intent,
        )
        if not staged:
            raise TeachingBindingConflictError("Teaching state changed during the Run")
        await MessageRepository(self._session).append(
            client_id, state.session_id, agent_id, role="assistant", content=result.reply, run_id=run_id,
        )
        control_payload = build_avatar_control_payload(
            command_id=avatar_command_id(run_id),
            avatar=result.avatar,
            fallback_reason=result.fallback_reason,
        )
        avatar_control = await self._process(
            client_id,
            run_id,
            RuntimeEvent(
                type=RuntimeEventType.AVATAR_CONTROL,
                payload=control_payload.model_dump(mode="json"),
            ),
            commit=False,
        )
        finished = await self._process(
            client_id, run_id, final_event, duration_ms=duration_ms,
            time_to_first_token_ms=time_to_first_token_ms, commit=False,
        )
        # SQLite 的提交一旦发出就可能成功。等待结果，避免断连将已成功的 Run 改成取消。
        commit_task = asyncio.create_task(self._session.commit())
        with CancelScope(shield=True):
            while not commit_task.done():
                try:
                    await asyncio.shield(commit_task)
                except asyncio.CancelledError:
                    continue
        commit_task.result()
        log.info("teaching_turn_committed client_id={} run_id={}", client_id, run_id)
        return tuple(item for item in (avatar_control, finished) if item is not None)

    async def _process_terminal(
        self,
        client_id: str,
        run_id: str,
        event: RuntimeEvent,
        execution_started: float,
    ) -> StreamedRunEvent | None:
        return await self._process(
            client_id,
            run_id,
            event,
            duration_ms=_elapsed_ms(execution_started),
        )

    async def _process(
        self,
        client_id: str,
        run_id: str,
        event: RuntimeEvent,
        *,
        duration_ms: int | None = None,
        time_to_first_token_ms: int | None = None,
        commit: bool = True,
    ) -> StreamedRunEvent | None:
        coro = self._process_once(
            client_id,
            run_id,
            event,
            duration_ms=duration_ms,
            time_to_first_token_ms=time_to_first_token_ms,
            commit=commit,
        )
        if not commit:
            return await coro
        # 已提交终态事件不再补抛取消，避免外层将其二次覆盖为 cancelled。
        return await _finish_before_cancel(
            coro,
            reraise_cancel=event.type not in TERMINAL_EVENTS,
        )

    async def _process_once(
        self,
        client_id: str,
        run_id: str,
        event: RuntimeEvent,
        *,
        duration_ms: int | None = None,
        time_to_first_token_ms: int | None = None,
        commit: bool = True,
    ) -> StreamedRunEvent | None:
        if event.type in TERMINAL_EVENTS:
            event = RuntimeEvent(
                type=event.type,
                payload={
                    **event.payload,
                    "duration_ms": duration_ms,
                    "time_to_first_token_ms": time_to_first_token_ms,
                },
            )
        status = RUN_EVENT_STATUSES.get(event.type)
        if status is not None:
            await self._runs.transition(
                client_id,
                run_id,
                status,
                error_type=_optional_string(event.payload.get("error_type")),
                duration_ms=duration_ms,
                time_to_first_token_ms=time_to_first_token_ms,
                commit=commit,
            )
        if event.type is RuntimeEventType.USAGE_UPDATED:
            run = await self._runs.record_usage(
                client_id,
                run_id,
                provider=_optional_string(event.payload.get("provider")),
                model=_optional_string(event.payload.get("model")),
                input_tokens=_optional_token_count(
                    event.payload.get("input_tokens")
                ),
                output_tokens=_optional_token_count(
                    event.payload.get("output_tokens")
                ),
                cache_read_tokens=_optional_token_count(
                    event.payload.get("cache_read_tokens")
                ),
                cache_write_tokens=_optional_token_count(
                    event.payload.get("cache_write_tokens")
                ),
            )
            event = RuntimeEvent(
                type=event.type,
                payload={
                    **event.payload,
                    "cost_usd": str(run.cost_usd) if run.cost_usd is not None else None,
                    "cost_status": run.cost_status,
                },
            )
        policy = self._events.policy_for(event)
        record = await self._events.process(client_id, run_id, event, commit=commit)
        if not policy.stream:
            return None
        return StreamedRunEvent(
            run_id=run_id,
            event=event,
            sequence=record.sequence if record is not None else None,
        )
