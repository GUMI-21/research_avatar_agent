"""Batch 11 dedicated regression suite: failures, fallback, cancel/replay, usage and ports."""

import asyncio
import json
import tempfile
import unittest
from collections.abc import AsyncIterator
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.agent import NativeAgentRuntime
from app.adapters.knowledge import HashEmbeddingAdapter
from app.adapters.llm import LLMClient, LLMRequest, LLMResult, LLMStreamChunk, LLMUsage
from app.adapters.llm.errors import LLMProviderError
from app.api.router import api_router
from app.core.database import Base, Database
from app.core.settings import get_settings
from app.main import create_app
from app.models import (
    MessageRecord,
    RunEventRecord,
    RunRecord,
    TeachingPresentationRecord,
)
from app.repositories import AgentRepository, RunEventRepository, SessionRepository, TeachingRepository
from app.schemas.llm import LLMProvider
from app.services.courses import CourseCatalog
from app.services.run_execution import RunExecutionService
from app.services.runtime_registry import RuntimeRegistry
from app.services.session_run_guard import SessionRunGuard
from app.services.teaching_output import MAX_TEACHING_OUTPUT_CHARS
from app.tools import ToolApprovalBroker


class ScriptedTeachingLLM(LLMClient):
    """Controllable single-call LLM double with chunked output, usage and blocking hooks."""

    def __init__(self) -> None:
        self.requests: list[LLMRequest] = []
        self.chunks: list[str] = [
            json.dumps({
                "schema_version": 1,
                "reply": "Great! あ is a. Which kana is i?",
                "avatar": {"expression": "happy", "action": "nod", "intensity": 0.4, "duration_ms": 800},
            })
        ]
        self.usage: LLMUsage | None = LLMUsage(input_tokens=24, output_tokens=9)
        self.error_after_chunks: Exception | None = None
        self.block = False
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.active = 0

    async def generate(self, request: LLMRequest) -> LLMResult:
        raise AssertionError("Teaching and workspace runs must not trigger a second generate() call")

    async def stream(self, request: LLMRequest) -> AsyncIterator[LLMStreamChunk]:
        self.requests.append(request)
        self.active += 1
        self.started.set()
        try:
            if self.block:
                await self.release.wait()
            for index, text in enumerate(self.chunks):
                chunk_usage = self.usage if index == 0 else None
                yield LLMStreamChunk(text, LLMProvider.MOCK, "teaching-regression", usage=chunk_usage)
            if self.error_after_chunks is not None:
                raise self.error_after_chunks
        finally:
            self.active -= 1


class TeachingRegressionTest(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.database = Database(f"sqlite+aiosqlite:///{Path(self.directory.name) / 'regression.db'}")
        self.catalog = CourseCatalog((Path(__file__).resolve().parents[2] / "courses",))
        self.guard = SessionRunGuard()
        self.llm = ScriptedTeachingLLM()
        self.app = FastAPI()
        registry = RuntimeRegistry()
        registry.register("native", lambda: NativeAgentRuntime(self.llm))
        self.app.state.database = self.database
        self.app.state.runtime_registry = registry
        self.app.state.embedding_client = HashEmbeddingAdapter()
        self.app.state.graph_checkpointer = InMemorySaver()
        self.app.state.tool_approval_broker = ToolApprovalBroker()
        self.app.state.course_catalog = self.catalog
        self.app.state.session_run_guard = self.guard
        self.app.include_router(api_router)
        self.client_context = TestClient(self.app)
        self.client = self.client_context.__enter__()
        self.session_id, self.unbound_session_id = self.client.portal.call(self._seed)
        self.headers = {"X-Client-ID": "client-a"}
        self.other_headers = {"X-Client-ID": "client-b"}
        binding = self.client.put(
            f"/api/v1/avatar/sessions/{self.session_id}/teaching",
            headers=self.headers,
            json={},
        )
        self.assertEqual(binding.status_code, 200)

    def tearDown(self) -> None:
        self.client.portal.call(self.llm.release.set)
        self.client.portal.call(self.database.dispose)
        self.client_context.__exit__(None, None, None)
        self.directory.cleanup()

    async def _seed(self) -> tuple[str, str]:
        async with self.database.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with self.database.session() as session:
            agent = await AgentRepository(session).create(
                "client-a",
                name="Kana Teacher",
                system_prompt="Teach Japanese kana clearly in English.",
            )
            sessions = SessionRepository(session)
            bound = await sessions.create("client-a", agent.id, title="Teaching")
            unbound = await sessions.create("client-a", agent.id, title="General")
            await session.commit()
            return bound.id, unbound.id

    def _finish_ws(self, socket) -> list[dict]:
        frames: list[dict] = []
        for _ in range(40):
            frame = socket.receive_json()
            frames.append(frame)
            if frame["type"] in {"run_finished", "run_failed", "run_cancelled", "error"}:
                return frames
        self.fail("Missing terminal WebSocket frame")

    async def _wait_idle(self) -> None:
        async with asyncio.timeout(3):
            while self.guard._active:
                await asyncio.sleep(0.001)

    async def _db_summary(self, session_id: str | None = None):
        target_session = session_id or self.session_id
        async with self.database.session() as session:
            runs = list((await session.scalars(select(RunRecord).order_by(RunRecord.created_at))).all())
            messages = list((await session.scalars(
                select(MessageRecord)
                .where(MessageRecord.session_id == target_session)
                .order_by(MessageRecord.sequence)
            )).all())
            presentations = list((await session.scalars(select(TeachingPresentationRecord))).all())
            events = list((await session.scalars(
                select(RunEventRecord).order_by(RunEventRecord.run_id, RunEventRecord.sequence)
            )).all())
            state = await TeachingRepository(session).get("client-a", self.session_id)
            return runs, messages, presentations, events, state

    def test_scenario_1_failures_and_bad_outputs_preserve_usage_without_leaking_raw_json(self) -> None:
        secret_token = "SECRET_RAW_MODEL_PAYLOAD_999"
        cases = (
            ("corrupt_json", [f'{{"reply":"{secret_token}'], None),
            ("blank_reply", [json.dumps({"schema_version": 1, "reply": "   ", "avatar": {"expression": "happy"}})], None),
            ("over_buffer_limit", [f'{{"reply":"{secret_token}', "a" * MAX_TEACHING_OUTPUT_CHARS], None),
            (
                "provider_error",
                [f'{{"reply":"{secret_token}'],
                LLMProviderError(LLMProvider.MOCK, f"upstream failure {secret_token}", status_code=503),
            ),
        )
        for index, (label, chunks, error_after) in enumerate(cases, start=1):
            with self.subTest(case=label):
                self.llm.chunks = chunks
                self.llm.usage = LLMUsage(input_tokens=10 + index, output_tokens=3 + index)
                self.llm.error_after_chunks = error_after

                http_response = self.client.post(
                    "/api/v1/avatar/chat",
                    headers=self.headers,
                    json={"session_id": self.session_id, "message": f"http-{label}"},
                )
                self.assertEqual(http_response.status_code, 502)
                self.assertNotIn(secret_token, http_response.text)

                with self.client.websocket_connect("/api/v1/ws?client_id=client-a") as socket:
                    socket.send_json({
                        "type": "send_message",
                        "session_id": self.session_id,
                        "content": f"ws-{label}",
                    })
                    frames = self._finish_ws(socket)
                    self.assertEqual(frames[-1]["type"], "run_failed")
                    self.assertEqual(socket.receive_json()["code"], "run_failed")
                    self.assertFalse(any(f["type"] == "assistant_delta" for f in frames))
                    self.assertFalse(any(f["type"] == "avatar_control" for f in frames))
                    self.assertNotIn(secret_token, json.dumps(frames))
                    self.client.portal.call(self._wait_idle)

        # Each of the 4 cases ran once via HTTP and once via WS = 8 total LLM calls (no retries).
        self.assertEqual(len(self.llm.requests), 8)
        runs, messages, presentations, events, state = self.client.portal.call(self._db_summary)
        self.assertEqual(len(runs), 8)
        self.assertTrue(all(run.status == "failed" for run in runs))
        self.assertTrue(all((run.input_tokens or 0) > 10 for run in runs))
        self.assertTrue(all((run.output_tokens or 0) > 3 for run in runs))
        self.assertEqual(presentations, [])
        self.assertTrue(all(message.role == "user" for message in messages))
        self.assertEqual((state.completed_turns, state.state_version), (0, 1))
        for run in runs:
            run_events = [event for event in events if event.run_id == run.id]
            self.assertEqual(sum(1 for event in run_events if event.event_type == "run_failed"), 1)
            self.assertEqual(sum(1 for event in run_events if event.event_type == "avatar_control"), 0)

    def test_scenario_2_invalid_avatar_fallback_matches_ws_and_presentation_query(self) -> None:
        self.llm.chunks = [
            json.dumps({
                "schema_version": 1,
                "reply": "Nice try! Let's review う (u) together.",
                "avatar": {"expression": "ecstatic", "action": "backflip", "intensity": 9.5, "duration_ms": -1},
            })
        ]
        with self.client.websocket_connect("/api/v1/ws?client_id=client-a") as socket:
            socket.send_json({"type": "send_message", "session_id": self.session_id, "content": "u?"})
            frames = self._finish_ws(socket)
            self.client.portal.call(self._wait_idle)

        self.assertEqual(frames[-1]["type"], "run_finished")
        self.assertEqual(frames[-2]["type"], "avatar_control")
        deltas = [frame["payload"]["text"] for frame in frames if frame["type"] == "assistant_delta"]
        self.assertEqual(deltas, ["Nice try! Let's review う (u) together."])

        run_id = frames[-1]["run_id"]
        control = frames[-2]["payload"]
        self.assertEqual(control["command_id"], f"avatar:{run_id}")
        self.assertEqual(
            control["avatar"],
            {"expression": "neutral", "action": "idle", "intensity": 0.0, "duration_ms": 0},
        )
        self.assertEqual(control["fallback_reason"], "invalid_avatar")
        self.assertEqual(control["expired_action_policy"], "drop")

        presentation_resp = self.client.get(
            f"/api/v1/avatar/runs/{run_id}/presentation",
            headers=self.headers,
        )
        self.assertEqual(presentation_resp.status_code, 200)
        presentation = presentation_resp.json()
        self.assertEqual(presentation["run_id"], run_id)
        self.assertEqual(presentation["command_id"], control["command_id"])
        self.assertEqual(presentation["avatar"], control["avatar"])
        self.assertEqual(presentation["fallback_reason"], "invalid_avatar")
        self.assertEqual(presentation["schema_version"], 1)

        _, messages, presentations, events, state = self.client.portal.call(self._db_summary)
        self.assertEqual([m.role for m in messages], ["user", "assistant"])
        self.assertEqual(messages[1].content, "Nice try! Let's review う (u) together.")
        self.assertEqual(len(presentations), 1)
        self.assertEqual(sum(1 for e in events if e.event_type == "avatar_control"), 1)
        self.assertEqual((state.completed_turns, state.state_version), (1, 2))

    def test_scenario_3_cancel_disconnect_recovery_replay_idempotency_and_isolation(self) -> None:
        # 3a-1: Cancel during terminal staging + verify repeated cancel during rollback is safe.
        staging_hit = asyncio.Event()
        original_append = RunEventRepository.append
        original_rollback = AsyncSession.rollback
        rollback_started = asyncio.Event()
        rollback_release = asyncio.Event()

        async def pause_on_finished(repo, client_id, run_id, event):
            record = await original_append(repo, client_id, run_id, event)
            if event.type.value == "run_finished":
                staging_hit.set()
                await asyncio.Future()
            return record

        async def slow_rollback(session):
            rollback_started.set()
            await rollback_release.wait()
            return await original_rollback(session)

        async def run_double_cancel_during_rollback():
            async with self.database.session() as session:
                service = RunExecutionService(
                    session,
                    self.app.state.runtime_registry,
                    course_catalog=self.catalog,
                    session_run_guard=self.guard,
                )

                async def consume():
                    return [item async for item in service.stream("client-a", self.session_id, "cancel-stage")]

                with (
                    patch.object(RunEventRepository, "append", pause_on_finished),
                    patch.object(AsyncSession, "rollback", slow_rollback),
                ):
                    task = asyncio.create_task(consume())
                    await asyncio.wait_for(staging_hit.wait(), timeout=3)
                    task.cancel()
                    await asyncio.wait_for(rollback_started.wait(), timeout=3)
                    # Trigger a second cancellation while rollback is still in flight.
                    task.cancel()
                    await asyncio.sleep(0)
                    rollback_release.set()
                    with self.assertRaises(asyncio.CancelledError):
                        await asyncio.wait_for(task, timeout=3)

        self.client.portal.call(run_double_cancel_during_rollback)

        # 3a-2: WS disconnect while blocked in LLM -> cancelled & guard released.
        self.llm.block = True
        self.llm.started.clear()
        with self.client.websocket_connect("/api/v1/ws?client_id=client-a") as socket:
            socket.send_json({"type": "send_message", "session_id": self.session_id, "content": "disconnect-turn"})
            self.assertEqual(socket.receive_json()["type"], "run_started")
            self.client.portal.call(lambda: asyncio.wait_for(self.llm.started.wait(), 3))
        self.client.portal.call(self._wait_idle)
        self.assertEqual(self.llm.active, 0)

        runs, _, presentations, events, state = self.client.portal.call(self._db_summary)
        self.assertEqual([run.status for run in runs], ["cancelled", "cancelled"])
        self.assertEqual(presentations, [])
        self.assertEqual(sum(1 for e in events if e.event_type == "avatar_control"), 0)
        for run in runs:
            self.assertEqual(
                sum(1 for e in events if e.run_id == run.id and e.event_type == "run_cancelled"),
                1,
            )
        self.assertEqual((state.completed_turns, state.state_version), (0, 1))

        # 3b: Subsequent turn succeeds normally; reconnect resume_run replays exact avatar_control.
        self.llm.block = False
        with self.client.websocket_connect("/api/v1/ws?client_id=client-a") as socket:
            socket.send_json({"type": "send_message", "session_id": self.session_id, "content": "real-turn"})
            live_frames = self._finish_ws(socket)
            self.client.portal.call(self._wait_idle)

        self.assertEqual(live_frames[-1]["type"], "run_finished")
        self.assertEqual(live_frames[-2]["type"], "avatar_control")
        completed_run_id = live_frames[-1]["run_id"]
        live_control = live_frames[-2]["payload"]

        with self.client.websocket_connect("/api/v1/ws?client_id=client-a") as reconnected:
            reconnected.send_json({"type": "resume_run", "run_id": completed_run_id, "after_sequence": 0})
            replayed = self._finish_ws(reconnected)
            replay_done = reconnected.receive_json()
            self.assertEqual(replay_done["type"], "replay_complete")
            replayed_controls = [frame for frame in replayed if frame["type"] == "avatar_control"]
            self.assertEqual(len(replayed_controls), 1)
            self.assertEqual(replayed_controls[0]["payload"], live_control)
            self.assertEqual(replayed_controls[0]["payload"]["command_id"], f"avatar:{completed_run_id}")
            self.assertEqual(replayed_controls[0]["payload"]["issued_at"], live_control["issued_at"])
            self.assertEqual(replayed_controls[0]["payload"]["expires_at"], live_control["expires_at"])
            self.assertEqual(replayed_controls[0]["payload"]["expired_action_policy"], "drop")

        runs_after, _, presentations_after, _, state_after = self.client.portal.call(self._db_summary)
        self.assertEqual([run.status for run in runs_after], ["cancelled", "cancelled", "completed"])
        self.assertEqual(len(presentations_after), 1)
        self.assertEqual((state_after.completed_turns, state_after.state_version), (1, 2))

        # 3c: Cross-client isolation on presentation REST & WS resume_run.
        forbidden_rest = self.client.get(
            f"/api/v1/avatar/runs/{completed_run_id}/presentation",
            headers=self.other_headers,
        )
        self.assertEqual(forbidden_rest.status_code, 404)

        with self.client.websocket_connect("/api/v1/ws?client_id=client-b") as other_socket:
            other_socket.send_json({"type": "resume_run", "run_id": completed_run_id, "after_sequence": 0})
            frame = other_socket.receive_json()
            self.assertEqual(frame["type"], "replay_complete")
            self.assertEqual(frame["count"], 0)

    def test_scenario_4_single_llm_call_per_turn_and_usage_api_correlation(self) -> None:
        self.llm.usage = LLMUsage(input_tokens=31, output_tokens=11)
        http_resp = self.client.post(
            "/api/v1/avatar/chat",
            headers=self.headers,
            json={"session_id": self.session_id, "message": "HTTP turn"},
        )
        self.assertEqual(http_resp.status_code, 200)
        http_run_id = http_resp.json()["run_id"]

        self.llm.usage = LLMUsage(input_tokens=42, output_tokens=17)
        with self.client.websocket_connect("/api/v1/ws?client_id=client-a") as socket:
            socket.send_json({"type": "send_message", "session_id": self.session_id, "content": "WS turn"})
            ws_frames = self._finish_ws(socket)
            self.client.portal.call(self._wait_idle)
        ws_run_id = ws_frames[-1]["run_id"]

        # Strictly 1 LLM call per teaching turn (no hidden second affect call).
        self.assertEqual(len(self.llm.requests), 2)

        usage_resp = self.client.get("/api/v1/usage/runs?limit=20", headers=self.headers)
        self.assertEqual(usage_resp.status_code, 200)
        usage_by_id = {item["id"]: item for item in usage_resp.json()["runs"]}
        self.assertIn(http_run_id, usage_by_id)
        self.assertIn(ws_run_id, usage_by_id)
        self.assertEqual(
            (usage_by_id[http_run_id]["input_tokens"], usage_by_id[http_run_id]["output_tokens"], usage_by_id[http_run_id]["status"]),
            (31, 11, "completed"),
        )
        self.assertEqual(
            (usage_by_id[ws_run_id]["input_tokens"], usage_by_id[ws_run_id]["output_tokens"], usage_by_id[ws_run_id]["status"]),
            (42, 17, "completed"),
        )

    def test_scenario_5_unregistered_optional_avatar_ports_have_no_side_effects(self) -> None:
        # Phase 2B-1 mounts default offline HeuristicEmotionAnalyzer; speech ports remain None until Phase 3.
        fresh_app = create_app(get_settings())
        try:
            for attr in ("speech_recognizer", "speech_synthesizer"):
                self.assertIsNone(getattr(fresh_app.state, attr, None))
            self.assertIsNotNone(getattr(fresh_app.state, "emotion_analyzer", None))
        finally:
            self.client.portal.call(fresh_app.state.database.dispose)

        # Verify both teaching session and normal unbound workspace session run cleanly without ports.
        http_teaching = self.client.post(
            "/api/v1/avatar/chat",
            headers=self.headers,
            json={"session_id": self.session_id, "message": "Start lesson"},
        )
        self.assertEqual(http_teaching.status_code, 200)

        self.llm.chunks = ["Plain workspace reply without teaching JSON."]
        with self.client.websocket_connect("/api/v1/ws?client_id=client-a") as socket:
            socket.send_json({
                "type": "send_message",
                "session_id": self.unbound_session_id,
                "content": "Summarize my notes",
            })
            ws_frames = self._finish_ws(socket)
            self.client.portal.call(self._wait_idle)

        self.assertEqual(ws_frames[-1]["type"], "run_finished")
        self.assertEqual(
            [f["payload"]["text"] for f in ws_frames if f["type"] == "assistant_delta"],
            ["Plain workspace reply without teaching JSON."],
        )
        self.assertFalse(any(f["type"] == "avatar_control" for f in ws_frames))
        self.assertEqual(len(self.llm.requests), 2)
