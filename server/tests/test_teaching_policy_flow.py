"""End-to-end HTTP and WebSocket integration tests for teaching policy & template progress."""

import asyncio
import json
import unittest
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.adapters.agent import NativeAgentRuntime
from app.adapters.llm import LLMClient, LLMRequest, LLMResult, LLMStreamChunk, LLMUsage
from app.api.router import api_router
from app.core.database import Base, Database
from app.models import TeachingPresentationRecord
from app.repositories import AgentRepository, SessionRepository, TeachingRepository
from app.schemas.llm import LLMProvider
from app.services.courses import CourseCatalog
from app.services.runtime_registry import RuntimeRegistry
from app.services.session_run_guard import SessionRunGuard
from app.tools import ToolApprovalBroker


class ScriptedSequenceLLM(LLMClient):
    """Programmable streaming LLM returning queued JSON turns or pausing for cancellation."""

    def __init__(self) -> None:
        self.queue: list[str] = []
        self.requests: list[LLMRequest] = []
        self.hold_next: asyncio.Event | None = None
        self.started: asyncio.Event | None = None

    async def generate(self, request: LLMRequest) -> LLMResult:
        raise AssertionError("Teaching execution must use a single streaming LLM call")

    async def stream(self, request: LLMRequest) -> AsyncIterator[LLMStreamChunk]:
        self.requests.append(request)
        if self.started is not None:
            self.started.set()
        if self.hold_next is not None:
            await self.hold_next.wait()
        payload = self.queue.pop(0) if self.queue else '{"schema_version":1,"reply":"OK"}'
        yield LLMStreamChunk(payload, LLMProvider.MOCK, "policy-flow-test", usage=LLMUsage(20, 10))


def _turn_json(reply: str, avatar: dict[str, Any]) -> str:
    return json.dumps({"schema_version": 1, "reply": reply, "avatar": avatar}, ensure_ascii=False)


class TeachingPolicyFlowTest(unittest.TestCase):
    def setUp(self) -> None:
        self.database = Database("sqlite+aiosqlite:///:memory:")
        self.llm = ScriptedSequenceLLM()
        self.registry = RuntimeRegistry()
        self.registry.register("native", lambda: NativeAgentRuntime(self.llm))
        self.catalog = CourseCatalog((Path(__file__).resolve().parents[2] / "courses",))
        self.guard = SessionRunGuard()
        self.app = FastAPI()
        self.app.state.database = self.database
        self.app.state.runtime_registry = self.registry
        self.app.state.course_catalog = self.catalog
        self.app.state.session_run_guard = self.guard
        self.app.state.embedding_client = None
        self.app.state.graph_checkpointer = None
        self.app.state.tool_approval_broker = ToolApprovalBroker()
        self.app.state.skill_catalog = None
        self.app.include_router(api_router)
        self.headers = {"X-Client-ID": "client-a"}
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.agent_id = self.client.portal.call(self._init_db)

    def tearDown(self) -> None:
        self.client.portal.call(self.database.dispose)
        self.client.__exit__(None, None, None)

    async def _init_db(self) -> str:
        async with self.database.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with self.database.session() as session:
            agent = await AgentRepository(session).create(
                "client-a", name="Kana Teacher", system_prompt="Teach kana clearly.",
            )
            await session.commit()
            return agent.id

    async def _new_session(self) -> str:
        async with self.database.session() as session:
            conversation = await SessionRepository(session).create("client-a", self.agent_id)
            await session.commit()
            return conversation.id

    def _bind_session(self, policy: str) -> str:
        session_id = self.client.portal.call(self._new_session)
        resp = self.client.put(
            f"/api/v1/avatar/sessions/{session_id}/teaching",
            headers=self.headers,
            json={"expression_policy": policy},
        )
        self.assertEqual(resp.status_code, 200)
        return session_id

    def _run_ws_turn(self, session_id: str, content: str) -> list[dict[str, Any]]:
        frames: list[dict[str, Any]] = []
        with self.client.websocket_connect("/api/v1/ws?client_id=client-a") as ws:
            ws.send_json({"type": "send_message", "session_id": session_id, "content": content})
            for _ in range(30):
                frame = ws.receive_json()
                frames.append(frame)
                if frame["type"] in ("run_finished", "run_failed", "run_cancelled", "error"):
                    return frames
        self.fail(f"Missing terminal WS frame; received: {frames}")

    def test_rule_based_full_hiragana_vowels_lesson_over_http_and_ws(self) -> None:
        session_id = self._bind_session("rule_based")
        bogus_avatar = {"expression": "angry", "action": "execute_script", "intensity": 9.9, "duration_ms": -1}

        # Turn 1 (WS): opening turn -> relaxed/wave even when model outputs invalid avatar.
        self.llm.queue.append(_turn_json("Welcome! Let's learn あ い う え お. Which one is 'a'?", bogus_avatar))
        frames = self._run_ws_turn(session_id, "Start lesson")
        control = next(item["payload"] for item in frames if item["type"] == "avatar_control")
        finished = next(item for item in frames if item["type"] == "run_finished")
        expected_start = {"expression": "relaxed", "action": "wave", "intensity": 0.4, "duration_ms": 1400}
        self.assertEqual(control["avatar"], expected_start)
        self.assertIsNone(control["fallback_reason"])
        self.assertEqual(finished["payload"]["teaching"], {
            "schema_version": 1, "avatar": expected_start, "fallback_reason": None,
            "expression_policy": "rule_based", "policy_reason": "rule:lesson_start",
        })
        pres1 = self.client.get(f"/api/v1/avatar/runs/{finished['run_id']}/presentation", headers=self.headers).json()
        self.assertEqual(pres1["avatar"], expected_start)
        self.assertEqual((pres1["expression_policy"], pres1["policy_reason"]), ("rule_based", "rule:lesson_start"))

        # Turn 2 (HTTP): first correct answer advances item 0 -> 1 and verifies step prompt context.
        self.llm.queue.append(_turn_json("That's right! あ is a. Which one is i?", bogus_avatar))
        r2 = self.client.post("/api/v1/avatar/chat", headers=self.headers, json={"session_id": session_id, "message": "あ"}).json()
        self.assertIn("expression_policy: rule_based", self.llm.requests[-1].instructions)
        self.assertIn("current_stage: demo", self.llm.requests[-1].instructions)
        self.assertIn("current_item: あ (a) (1/5)", self.llm.requests[-1].instructions)
        self.assertEqual(r2["avatar"], {"expression": "happy", "action": "nod", "intensity": 0.5, "duration_ms": 900})
        self.assertEqual((r2["expression_policy"], r2["policy_reason"], r2["fallback_reason"]), ("rule_based", "rule:correct_answer", None))

        # Turn 3 (HTTP): first mistake -> incorrect_answer (neutral/nod), consecutive_errors=1.
        self.llm.queue.append(_turn_json("Not quite! The correct reading is i. Try again.", bogus_avatar))
        r3 = self.client.post("/api/v1/avatar/chat", headers=self.headers, json={"session_id": session_id, "message": "う"}).json()
        self.assertEqual(r3["avatar"], {"expression": "neutral", "action": "nod", "intensity": 0.25, "duration_ms": 700})
        self.assertEqual(r3["policy_reason"], "rule:incorrect_answer")

        # Turn 4 (HTTP): second consecutive mistake -> repeated_error (relaxed/idle), consecutive_errors=2.
        self.llm.queue.append(_turn_json("Almost! Actually え is e.", bogus_avatar))
        r4 = self.client.post("/api/v1/avatar/chat", headers=self.headers, json={"session_id": session_id, "message": "え"}).json()
        self.assertEqual(r4["avatar"], {"expression": "relaxed", "action": "idle", "intensity": 0.35, "duration_ms": 1200})
        self.assertEqual(r4["policy_reason"], "rule:repeated_error")

        # Turn 5 (HTTP): explicit hint request -> hint_request (neutral/nod), preserves errors=2 and item=1.
        self.llm.queue.append(_turn_json("Hint: い has two short vertical strokes.", bogus_avatar))
        r5 = self.client.post("/api/v1/avatar/chat", headers=self.headers, json={"session_id": session_id, "message": "Can I get a hint?"}).json()
        self.assertEqual(r5["avatar"], {"expression": "neutral", "action": "nod", "intensity": 0.25, "duration_ms": 700})
        self.assertEqual(r5["policy_reason"], "rule:hint_request")

        # Turns 6..8 (HTTP): three correct answers advance items 2, 3, 4 and clear consecutive_errors.
        for user_ans, teacher_reply in (
            ("い", "Correct! い is i. Which one is u?"),
            ("う", "Well done! う is u. Which one is e?"),
            ("え", "Great job! え is e. Which one is o?"),
        ):
            self.llm.queue.append(_turn_json(teacher_reply, bogus_avatar))
            resp = self.client.post("/api/v1/avatar/chat", headers=self.headers, json={"session_id": session_id, "message": user_ans}).json()
            self.assertEqual(resp["policy_reason"], "rule:correct_answer")

        # Turn 9 (WS): fifth vowel completes lesson -> happy/wave, lesson_completed=True, stage=review.
        self.llm.queue.append(_turn_json("Spot on! お is o. You completed all five vowels!", bogus_avatar))
        done_frames = self._run_ws_turn(session_id, "お")
        done_ctrl = next(item["payload"] for item in done_frames if item["type"] == "avatar_control")
        done_fin = next(item for item in done_frames if item["type"] == "run_finished")
        expected_done = {"expression": "happy", "action": "wave", "intensity": 0.65, "duration_ms": 1800}
        self.assertEqual(done_ctrl["avatar"], expected_done)
        self.assertEqual(done_fin["payload"]["teaching"]["policy_reason"], "rule:lesson_complete")
        pres_done = self.client.get(f"/api/v1/avatar/runs/{done_fin['run_id']}/presentation", headers=self.headers).json()
        self.assertEqual(pres_done["avatar"], expected_done)
        self.assertEqual(pres_done["policy_reason"], "rule:lesson_complete")

        state = self.client.get(f"/api/v1/avatar/sessions/{session_id}/teaching", headers=self.headers).json()
        self.assertEqual(state["current_stage"], "review")
        self.assertEqual(state["current_item_index"], 5)
        self.assertEqual(state["consecutive_errors"], 0)
        self.assertTrue(state["lesson_completed"])
        self.assertEqual(state["completed_turns"], 9)

        # Turn 10 (HTTP): prompt reflects all_items_covered and completed review state.
        self.llm.queue.append(_turn_json("That's right! Great review.", bogus_avatar))
        r10 = self.client.post("/api/v1/avatar/chat", headers=self.headers, json={"session_id": session_id, "message": "お is o"}).json()
        self.assertIn("all_items_covered: true", self.llm.requests[-1].instructions)
        self.assertIn("lesson_completed: True", self.llm.requests[-1].instructions)
        self.assertEqual(r10["policy_reason"], "rule:correct_answer")

    def test_neutral_and_joint_llm_policies_behave_consistently(self) -> None:
        neutral_sid = self._bind_session("neutral")
        strong_avatar = {"expression": "happy", "action": "wave", "intensity": 0.8, "duration_ms": 1500}
        self.llm.queue.append(_turn_json("Welcome to hiragana!", strong_avatar))
        res = self.client.post("/api/v1/avatar/chat", headers=self.headers, json={"session_id": neutral_sid, "message": "hi"}).json()
        self.assertEqual(res["avatar"], {"expression": "neutral", "action": "idle", "intensity": 0.0, "duration_ms": 0})
        self.assertIsNone(res["fallback_reason"])
        self.assertEqual((res["expression_policy"], res["policy_reason"]), ("neutral", "neutral_baseline"))
        pres = self.client.get(f"/api/v1/avatar/runs/{res['run_id']}/presentation", headers=self.headers).json()
        self.assertEqual((pres["avatar"], pres["policy_reason"]), (res["avatar"], "neutral_baseline"))

        joint_sid = self._bind_session("joint_llm")
        self.llm.queue.append(_turn_json("Let's start!", strong_avatar))
        j1 = self.client.post("/api/v1/avatar/chat", headers=self.headers, json={"session_id": joint_sid, "message": "start"}).json()
        self.assertEqual(j1["avatar"], strong_avatar)
        self.assertEqual((j1["fallback_reason"], j1["policy_reason"]), (None, "llm_suggested"))

        self.llm.queue.append(_turn_json("Try again.", {"expression": "bad", "action": "jump"}))
        j2 = self.client.post("/api/v1/avatar/chat", headers=self.headers, json={"session_id": joint_sid, "message": "wrong"}).json()
        self.assertEqual(j2["avatar"], {"expression": "neutral", "action": "idle", "intensity": 0.0, "duration_ms": 0})
        self.assertEqual((j2["fallback_reason"], j2["policy_reason"]), ("invalid_avatar", "llm_fallback_neutral"))

    def test_failed_and_cancelled_turns_do_not_advance_template_progress(self) -> None:
        session_id = self._bind_session("rule_based")

        # Bad model JSON fails with 502 and leaves state completely untouched.
        self.llm.queue.append("{malformed-json")
        failed = self.client.post("/api/v1/avatar/chat", headers=self.headers, json={"session_id": session_id, "message": "hi"})
        self.assertEqual(failed.status_code, 502)

        # Cancelled WS run before commit also leaves state and presentations untouched.
        async def _setup_events() -> tuple[asyncio.Event, asyncio.Event]:
            return asyncio.Event(), asyncio.Event()

        started, hold = self.client.portal.call(_setup_events)
        self.llm.started, self.llm.hold_next = started, hold
        with self.client.websocket_connect("/api/v1/ws?client_id=client-a") as ws:
            ws.send_json({"type": "send_message", "session_id": session_id, "content": "hi"})
            first = ws.receive_json()
            self.assertEqual(first["type"], "run_started")
            self.client.portal.call(asyncio.wait_for, started.wait(), 5.0)
            ws.send_json({"type": "cancel_run", "run_id": first["run_id"]})
            terminal = None
            for _ in range(30):
                frame = ws.receive_json()
                if frame["type"] in ("run_cancelled", "run_finished", "run_failed", "error"):
                    terminal = frame["type"]
                    break
            self.assertEqual(terminal, "run_cancelled")

        state = self.client.get(f"/api/v1/avatar/sessions/{session_id}/teaching", headers=self.headers).json()
        self.assertEqual(state["current_stage"], "intro")
        self.assertEqual(state["current_item_index"], 0)
        self.assertEqual(state["consecutive_errors"], 0)
        self.assertFalse(state["lesson_completed"])
        self.assertEqual(state["completed_turns"], 0)
        self.assertEqual(state["state_version"], 1)

        async def _count_presentations() -> int:
            async with self.database.session() as session:
                rows = (await session.scalars(select(TeachingPresentationRecord))).all()
                return len(rows)

        self.assertEqual(self.client.portal.call(_count_presentations), 0)


if __name__ == "__main__":
    unittest.main()
