"""Teaching bindings are scoped, unique, transactional and separate from chat history."""

import unittest

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import Base, Database
from app.models import RunRecord, SessionRecord, TeachingSessionRecord
from app.repositories import (
    AgentRepository,
    SessionRepository,
    TeachingRepository,
    TeachingSessionNotFoundError,
)
from app.schemas.avatar import AvatarControl
from app.schemas.teaching import CourseSelection, TeachingChatResponse, TeachingSessionRead


class TeachingRepositoryTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.database = Database("sqlite+aiosqlite:///:memory:")
        async with self.database.engine.begin() as connection:
            await connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            await connection.run_sync(Base.metadata.create_all)
        async with self.database.session() as session:
            agent = await AgentRepository(session).create(
                "client-a", name="Teacher", system_prompt="Teach kana in English."
            )
            conversation = await SessionRepository(session).create("client-a", agent.id)
            self.session_id = conversation.id
            await session.commit()

    async def asyncTearDown(self) -> None:
        await self.database.dispose()

    async def _bind(self, session: AsyncSession) -> TeachingSessionRecord:
        return await TeachingRepository(session).create(
            "client-a", self.session_id,
            selection=CourseSelection(), course_version="a" * 64,
        )

    async def test_persists_selection_version_defaults_and_scope(self) -> None:
        async with self.database.session() as session:
            record = await self._bind(session)
            self.assertEqual(record.completed_turns, 0)
            self.assertEqual(record.state_version, 1)
            self.assertIsNotNone(record.created_at)
            self.assertIsNotNone(record.updated_at)
            await session.commit()

        async with self.database.session() as session:
            repository = TeachingRepository(session)
            record = await repository.get("client-a", self.session_id)
            self.assertIsNotNone(record)
            self.assertEqual(record.course_id, "gojuon-en")
            self.assertEqual(record.lesson_id, "hiragana-vowels")
            self.assertEqual(record.course_version, "a" * 64)
            self.assertIsNone(await repository.get("client-b", self.session_id))
            self.assertIsNone(await repository.get("client-a", "missing"))

    async def test_missing_and_cross_client_parents_are_rejected(self) -> None:
        async with self.database.session() as session:
            repository = TeachingRepository(session)
            for client_id, session_id in (
                ("client-b", self.session_id), ("client-a", "missing"),
            ):
                with self.subTest(client_id=client_id, session_id=session_id):
                    with self.assertRaisesRegex(TeachingSessionNotFoundError, "Session not found"):
                        await repository.create(
                            client_id, session_id,
                            selection=CourseSelection(), course_version="a" * 64,
                        )
            self.assertIsNone(await repository.get("client-a", self.session_id))

    async def test_one_binding_per_conversation(self) -> None:
        async with self.database.session() as session:
            await self._bind(session)
            await session.commit()
        async with self.database.session() as session:
            with self.assertRaises(IntegrityError):
                await self._bind(session)
            await session.rollback()
            record = await TeachingRepository(session).get("client-a", self.session_id)
            self.assertEqual(record.course_version, "a" * 64)

    async def test_repository_does_not_commit(self) -> None:
        async with self.database.session() as session:
            await self._bind(session)
            await session.rollback()
        async with self.database.session() as session:
            self.assertIsNone(await TeachingRepository(session).get("client-a", self.session_id))
            self.assertIsNotNone(await SessionRepository(session).get("client-a", self.session_id))

    async def test_progress_constraints(self) -> None:
        for invalid in (
            {"completed_turns": -1},
            {"state_version": 0},
            {"current_item_index": -1},
            {"consecutive_errors": -1},
        ):
            with self.subTest(invalid=invalid):
                async with self.database.session() as session:
                    record = await self._bind(session)
                    for name, value in invalid.items():
                        setattr(record, name, value)
                    with self.assertRaises(IntegrityError):
                        await session.flush()
                    await session.rollback()

    async def test_stage_turn_atomically_updates_progress_and_policy_audit(self) -> None:
        async with self.database.session() as session:
            conversation = await SessionRepository(session).get("client-a", self.session_id)
            assert conversation is not None
            run = RunRecord(
                id="run-1", client_id="client-a", session_id=self.session_id,
                agent_id=conversation.agent_id, runtime="native", status="running",
            )
            session.add(run)
            record = await TeachingRepository(session).create(
                "client-a", self.session_id,
                selection=CourseSelection(expression_policy="rule_based"),
                course_version="a" * 64,
                initial_stage="intro",
            )
            state = TeachingSessionRead.model_validate(record)
            result = TeachingChatResponse(
                schema_version=1, reply="Great job!", avatar=AvatarControl(),
                session_id=self.session_id, run_id="run-1", fallback_reason=None,
            )
            staged = await TeachingRepository(session).stage_turn(
                "client-a", state, result,
                next_stage="practice", next_item_index=1, next_consecutive_errors=0,
                lesson_completed=False, policy_reason="rule:correct_answer",
            )
            self.assertTrue(staged)
            await session.commit()

        async with self.database.session() as session:
            repo = TeachingRepository(session)
            updated = await repo.get("client-a", self.session_id)
            presentation = await repo.get_presentation("client-a", "run-1")
            assert updated is not None and presentation is not None
            self.assertEqual((updated.current_stage, updated.current_item_index, updated.completed_turns), ("practice", 1, 1))
            self.assertEqual((presentation.expression_policy, presentation.policy_reason), ("rule_based", "rule:correct_answer"))

    async def test_foreign_key_and_session_deletion(self) -> None:
        async with self.database.session() as session:
            session.add(TeachingSessionRecord(
                session_id="missing", client_id="client-a", course_id="gojuon-en",
                lesson_id="hiragana-vowels", course_version="a" * 64,
            ))
            with self.assertRaises(IntegrityError):
                await session.flush()
            await session.rollback()
            await self._bind(session)
            await session.commit()
            await session.execute(delete(SessionRecord).where(SessionRecord.id == self.session_id))
            await session.commit()
            self.assertIsNone(await TeachingRepository(session).get("client-a", self.session_id))
