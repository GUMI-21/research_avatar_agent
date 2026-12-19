"""Public teaching bindings validate catalog, Native runtime and client boundaries."""

import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import httpx
from fastapi import FastAPI
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.adapters.agent import RuntimeRequest
from app.api.router import api_router
from app.core.database import Base, Database
from app.models import MessageRecord, RunRecord, TeachingPresentationRecord, TeachingSessionRecord
from app.repositories import AgentRepository, SessionRepository, TeachingRepository
from app.schemas.avatar import AvatarControl, AvatarControlPayload, DEFAULT_AVATAR_CONTROL_TTL_MS
from app.schemas.teaching import CourseSelection
from app.services.courses import CourseCatalog
from app.services.teaching import TeachingBindingConflictError, TeachingService
from app.services.session_run_guard import SessionRunGuard


class TeachingRoutesTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.database = Database("sqlite+aiosqlite:///:memory:")
        async with self.database.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        self.course_root = Path(__file__).resolve().parents[2] / "courses"
        self.catalog = CourseCatalog((self.course_root,))
        self.app = FastAPI()
        self.app.state.database = self.database
        self.app.state.course_catalog = self.catalog
        self.app.state.session_run_guard = SessionRunGuard()
        self.app.include_router(api_router)
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://testserver",
            headers={"X-Client-ID": "client-a"},
        )
        self.session_id = await self._conversation("native")
        self.path = f"/api/v1/avatar/sessions/{self.session_id}/teaching"

    async def asyncTearDown(self) -> None:
        await self.client.aclose()
        await self.database.dispose()

    async def _conversation(self, runtime: str) -> str:
        async with self.database.session() as session:
            agent = await AgentRepository(session).create(
                "client-a", name=runtime, system_prompt="Teach kana.", runtime=runtime,
            )
            conversation = await SessionRepository(session).create("client-a", agent.id)
            await session.commit()
            return conversation.id

    async def test_course_list_exposes_only_public_metadata(self) -> None:
        response = await self.client.get("/api/v1/avatar/courses")
        self.assertEqual(response.status_code, 200)
        course = response.json()["courses"][0]
        self.assertEqual(set(course), {
            "id", "name", "description", "lesson_ids", "lesson_templates", "version_hash",
            "instruction_language", "target_language",
        })
        self.assertEqual(course["id"], "gojuon-en")
        self.assertIn("hiragana-vowels", course["lesson_ids"])
        self.assertEqual(
            [tpl["lesson_id"] for tpl in course["lesson_templates"]],
            ["hiragana-vowels", "hiragana-rows", "katakana-review"],
        )
        self.assertEqual(
            course["lesson_templates"][0]["items"],
            ["あ (a)", "い (i)", "う (u)", "え (e)", "お (o)"],
        )
        self.assertEqual((course["instruction_language"], course["target_language"]), ("en", "ja"))
        self.assertEqual(course["version_hash"], sha256(
            (self.course_root / "gojuon-en" / "SKILL.md").read_bytes()
        ).hexdigest())
        self.assertNotIn("## Teaching behavior", response.text)
        self.assertNotIn(str(self.course_root), response.text)
        self.app.state.course_catalog = CourseCatalog(())
        self.assertEqual((await self.client.get("/api/v1/avatar/courses")).json(), {"courses": []})

    async def test_all_routes_require_nonblank_client_header(self) -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://testserver",
        ) as anonymous:
            for headers in ({}, {"X-Client-ID": " "}):
                for method, path, kwargs in (
                    ("GET", "/api/v1/avatar/courses", {}),
                    ("GET", self.path, {}), ("PUT", self.path, {"json": {}}),
                    ("GET", "/api/v1/avatar/runs/run-1/presentation", {}),
                    ("POST", "/api/v1/avatar/preview", {"json": {}}),
                ):
                    with self.subTest(headers=headers, method=method, path=path):
                        response = await anonymous.request(method, path, headers=headers, **kwargs)
                        self.assertEqual(response.status_code, 422)

    async def test_binding_is_durable_idempotent_and_does_not_execute_model(self) -> None:
        self.assertEqual((await self.client.get(self.path)).status_code, 404)
        created = await self.client.put(self.path, json={})
        self.assertEqual(created.status_code, 200)
        self.assertEqual(created.json()["session_id"], self.session_id)
        self.assertEqual(created.json()["completed_turns"], 0)
        self.assertEqual(created.json()["state_version"], 1)
        self.assertTrue(created.json()["created_at"].endswith("Z"))
        self.assertEqual((await self.client.get(self.path)).json(), created.json())
        self.assertEqual(created.json()["course_version"], self.catalog.get("gojuon-en").version_hash)
        self.assertNotIn("client_id", created.json())
        async with self.database.session() as session:
            record = await TeachingRepository(session).get("client-a", self.session_id)
            record.completed_turns = 2
            record.state_version = 3
            await session.commit()
        before = (await self.client.get(self.path)).json()
        repeated = await self.client.put(self.path, json={})
        self.assertEqual(repeated.json(), before)
        async with self.database.session() as session:
            for model in (RunRecord, MessageRecord):
                self.assertEqual(await session.scalar(select(func.count()).select_from(model)), 0)

    async def test_missing_and_cross_client_sessions_are_not_visible(self) -> None:
        self.assertEqual((await self.client.put(self.path, json={})).status_code, 200)
        for method in ("GET", "PUT"):
            for path, headers in (
                (self.path, {"X-Client-ID": "client-b"}),
                ("/api/v1/avatar/sessions/missing/teaching", {"X-Client-ID": "client-a"}),
            ):
                with self.subTest(method=method, path=path, headers=headers):
                    kwargs = {"json": {}} if method == "PUT" else {}
                    response = await self.client.request(method, path, headers=headers, **kwargs)
                    self.assertEqual(response.status_code, 404)
        self.assertEqual((await self.client.get(self.path)).status_code, 200)

    async def test_non_native_sessions_cannot_bind(self) -> None:
        codex_session = await self._conversation("codex")
        path = f"/api/v1/avatar/sessions/{codex_session}/teaching"
        response = await self.client.put(path, json={})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "Teaching requires a Native Agent")
        self.assertEqual((await self.client.get(path)).status_code, 404)

    async def test_binding_requires_shared_guard(self) -> None:
        self.app.state.session_run_guard = None
        self.assertEqual((await self.client.put(self.path, json={})).status_code, 503)
        self.assertEqual((await self.client.get(self.path)).status_code, 404)

    async def test_agent_reference_must_also_belong_to_client(self) -> None:
        async with self.database.session() as session:
            foreign_agent = await AgentRepository(session).create(
                "client-b", name="Other teacher", system_prompt="Teach.",
            )
            conversation = await SessionRepository(session).get("client-a", self.session_id)
            conversation.agent_id = foreign_agent.id
            await session.commit()
        self.assertEqual((await self.client.put(self.path, json={})).status_code, 404)
        self.assertEqual((await self.client.get(self.path)).status_code, 404)

    async def test_unknown_courses_lessons_and_invalid_inputs_do_not_bind(self) -> None:
        for payload, status in (
            ({"course_id": "missing"}, 404), ({"lesson_id": "missing"}, 404),
            ({"course_id": "../../private"}, 422), ({"instruction_language": "zh"}, 422),
            ({"client_id": "client-b"}, 422), ({"course_version": "forged"}, 422),
            ({"completed_turns": 99}, 422), ({"state_version": 99}, 422),
        ):
            with self.subTest(payload=payload):
                response = await self.client.put(self.path, json=payload)
                self.assertEqual(response.status_code, status)
                self.assertEqual((await self.client.get(self.path)).status_code, 404)

    async def test_rebinding_and_script_changes_preserve_existing_state(self) -> None:
        original = await self.client.put(self.path, json={})
        course = self.catalog.get("gojuon-en")
        different = await self.client.put(self.path, json={"lesson_id": course.lesson_ids[1]})
        self.assertEqual(different.status_code, 409)
        changed_catalog = Mock(spec=CourseCatalog)
        changed_catalog.resolve.return_value = replace(course, version_hash="b" * 64)
        self.app.state.course_catalog = changed_catalog
        self.assertEqual((await self.client.put(self.path, json={})).status_code, 409)
        self.assertEqual((await self.client.get(self.path)).json(), original.json())
        self.app.state.course_catalog = CourseCatalog(())
        self.assertEqual((await self.client.put(self.path, json={})).status_code, 404)
        self.assertEqual((await self.client.get(self.path)).json(), original.json())

    async def test_expression_policy_binding_idempotency_conflict_and_adaptive_guard(self) -> None:
        # Unimplemented adaptive policy must fail closed with 409 without creating a binding.
        adaptive = await self.client.put(self.path, json={"expression_policy": "adaptive"})
        self.assertEqual(adaptive.status_code, 409)
        self.assertIn("Adaptive expression policy", adaptive.json()["detail"])
        self.assertEqual((await self.client.get(self.path)).status_code, 404)

        async with self.database.session() as session:
            base_conv = await SessionRepository(session).get("client-a", self.session_id)
            assert base_conv is not None
            native_agent_id = base_conv.agent_id

        for policy in ("rule_based", "neutral"):
            async with self.database.session() as session:
                conv = await SessionRepository(session).create("client-a", native_agent_id)
                await session.commit()
                session_id = conv.id
            path = f"/api/v1/avatar/sessions/{session_id}/teaching"
            bound = await self.client.put(path, json={"expression_policy": policy})
            self.assertEqual(bound.status_code, 200)
            body = bound.json()
            self.assertEqual(body["expression_policy"], policy)
            self.assertEqual(body["current_stage"], "intro")
            self.assertEqual(body["current_item_index"], 0)
            self.assertEqual(body["consecutive_errors"], 0)
            self.assertFalse(body["lesson_completed"])
            # Same policy rebind is idempotent; switching policy conflicts with 409.
            self.assertEqual((await self.client.put(path, json={"expression_policy": policy})).json(), body)
            conflict = await self.client.put(path, json={"expression_policy": "joint_llm"})
            self.assertEqual(conflict.status_code, 409)

        # Even if a legacy/dirty DB row carries expression_policy='adaptive', prepare_with_state fails closed before LLM billing.
        async with self.database.session() as session:
            dirty_conv = await SessionRepository(session).create("client-a", native_agent_id)
            course = self.catalog.get("gojuon-en")
            assert course is not None
            session.add(TeachingSessionRecord(
                session_id=dirty_conv.id, client_id="client-a", course_id="gojuon-en",
                lesson_id="hiragana-vowels", course_version=course.version_hash,
                expression_policy="adaptive",
            ))
            await session.commit()
            request = RuntimeRequest(
                client_id="client-a", session_id=dirty_conv.id, agent_id=native_agent_id,
                run_id="run-dirty", message="hi", system_prompt="Teach.",
            )
            with self.assertRaisesRegex(TeachingBindingConflictError, "Adaptive expression policy is not enabled yet"):
                await TeachingService(session, self.catalog).prepare_with_state(request)

    async def test_service_rolls_back_commit_failure(self) -> None:
        async with self.database.session() as session:
            with patch.object(session, "commit", AsyncMock(side_effect=RuntimeError("commit failed"))):
                with self.assertRaisesRegex(RuntimeError, "commit failed"):
                    await TeachingService(session, self.catalog).bind("client-a", self.session_id, CourseSelection())
            self.assertIsNone(await TeachingRepository(session).get("client-a", self.session_id))

    async def test_integrity_conflict_has_safe_error_and_rollback(self) -> None:
        error = IntegrityError("private statement", {}, Exception("private details"))
        async with self.database.session() as session:
            with patch.object(TeachingRepository, "create", AsyncMock(side_effect=error)):
                with self.assertRaisesRegex(TeachingBindingConflictError, "retry the request") as caught:
                    await TeachingService(session, self.catalog).bind("client-a", self.session_id, CourseSelection())
            self.assertNotIn("private", str(caught.exception))
            self.assertIsNone(await TeachingRepository(session).get("client-a", self.session_id))

    async def test_preview_validates_maps_and_falls_back_without_side_effects(self) -> None:
        # 预览不依赖目录、守卫或模型，也不创建会话/Run/呈现记录。
        self.app.state.course_catalog = None
        self.app.state.session_run_guard = None

        default_resp = await self.client.post("/api/v1/avatar/preview", json={})
        self.assertEqual(default_resp.status_code, 200)
        default_body = AvatarControlPayload.model_validate(default_resp.json())
        self.assertTrue(default_body.command_id.startswith("preview:"))
        self.assertEqual(default_body.avatar, AvatarControl())
        self.assertIsNone(default_body.fallback_reason)
        self.assertEqual(default_body.expired_action_policy, "drop")
        self.assertEqual(
            default_body.expires_at - default_body.issued_at,
            timedelta(milliseconds=DEFAULT_AVATAR_CONTROL_TTL_MS),
        )

        custom_resp = await self.client.post("/api/v1/avatar/preview", json={
            "schema_version": 1,
            "avatar": {"expression": "happy", "action": "nod", "intensity": 0.4, "duration_ms": 25_000},
        })
        self.assertEqual(custom_resp.status_code, 200)
        custom_body = custom_resp.json()
        self.assertEqual(custom_body["avatar"], {
            "expression": "happy", "action": "nod", "intensity": 0.4, "duration_ms": 25_000,
        })
        self.assertIsNone(custom_body["fallback_reason"])
        self.assertTrue(custom_body["issued_at"].endswith("Z"))
        self.assertTrue(custom_body["expires_at"].endswith("Z"))
        self.assertEqual(
            datetime.fromisoformat(custom_body["expires_at"]) - datetime.fromisoformat(custom_body["issued_at"]),
            timedelta(milliseconds=25_000),
        )
        self.assertNotEqual(custom_body["command_id"], default_body.command_id)

        for bad_avatar in (
            None, [], "happy", {"action": "execute_script"},
            {"intensity": 1.5}, {"duration_ms": -1}, {"duration_ms": True},
            {"expression": "happy", "script": "private-payload"},
        ):
            with self.subTest(bad_avatar=bad_avatar):
                fallback = await self.client.post("/api/v1/avatar/preview", json={"avatar": bad_avatar})
                self.assertEqual(fallback.status_code, 200)
                body = fallback.json()
                self.assertEqual(body["avatar"], AvatarControl().model_dump(mode="json"))
                self.assertEqual(body["fallback_reason"], "invalid_avatar")
                self.assertNotIn("private-payload", fallback.text)

        for invalid_request in (
            {"schema_version": 2}, {"schema_version": True}, {"schema_version": 1.0}, {"schema_version": "1"},
            {"session_id": self.session_id}, {"client_id": "client-b"}, {"command_id": "forged"}, {"thoughts": "x"},
        ):
            with self.subTest(invalid_request=invalid_request):
                rejected = await self.client.post("/api/v1/avatar/preview", json=invalid_request)
                self.assertEqual(rejected.status_code, 422)

        async with self.database.session() as session:
            for model in (RunRecord, MessageRecord, TeachingPresentationRecord):
                self.assertEqual(await session.scalar(select(func.count()).select_from(model)), 0)
