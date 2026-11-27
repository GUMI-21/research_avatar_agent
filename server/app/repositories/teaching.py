"""Client-scoped teaching state persistence; callers own validation and transactions."""

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import RunRecord, TeachingPresentationRecord, TeachingSessionRecord
from app.repositories.session import SessionRepository
from app.schemas.teaching import CourseSelection, TeachingChatResponse, TeachingSessionRead
from logs import log


class TeachingSessionNotFoundError(LookupError):
    pass


class TeachingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        client_id: str,
        session_id: str,
        *,
        selection: CourseSelection,
        course_version: str,
    ) -> TeachingSessionRecord:
        # 不仅检查外键存在，还要防止绑定其他客户端的对话。
        if await SessionRepository(self._session).get(client_id, session_id) is None:
            raise TeachingSessionNotFoundError("Session not found")
        record = TeachingSessionRecord(
            client_id=client_id,
            session_id=session_id,
            course_id=selection.course_id,
            lesson_id=selection.lesson_id,
            course_version=course_version,
        )
        self._session.add(record)
        await self._session.flush()
        log.info(
            "db_mutation_staged table=teaching_session_states business=avatar_teaching "
            "action=create client_id={} session_id={}",
            client_id, session_id,
        )
        return record

    async def get(self, client_id: str, session_id: str) -> TeachingSessionRecord | None:
        statement = select(TeachingSessionRecord).where(
            TeachingSessionRecord.client_id == client_id,
            TeachingSessionRecord.session_id == session_id,
        )
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def get_presentation(
        self, client_id: str, run_id: str,
    ) -> TeachingPresentationRecord | None:
        statement = select(TeachingPresentationRecord).where(
            TeachingPresentationRecord.client_id == client_id,
            TeachingPresentationRecord.run_id == run_id,
        )
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def stage_turn(
        self, client_id: str, state: TeachingSessionRead, result: TeachingChatResponse,
    ) -> bool:
        # 以生成提示时的版本做条件更新，避免过期轮次推进会话。
        binding = TeachingSessionRecord
        statement = (
            update(binding)
            .where(
                binding.client_id == client_id,
                binding.session_id == result.session_id,
                binding.course_id == state.course_id,
                binding.lesson_id == state.lesson_id,
                binding.course_version == state.course_version,
                binding.state_version == state.state_version,
                select(RunRecord.id).where(
                    RunRecord.id == result.run_id, RunRecord.client_id == client_id,
                    RunRecord.session_id == binding.session_id, RunRecord.status == "running",
                ).exists(),
            )
            .values(completed_turns=binding.completed_turns + 1, state_version=binding.state_version + 1)
            .returning(binding.session_id)
        )
        if (await self._session.execute(statement)).scalar_one_or_none() is None:
            return False
        self._session.add(TeachingPresentationRecord(
            run_id=result.run_id, client_id=client_id, course_id=state.course_id,
            lesson_id=state.lesson_id, course_version=state.course_version,
            schema_version=result.schema_version, avatar=result.avatar.model_dump(mode="json"),
            fallback_reason=result.fallback_reason,
        ))
        await self._session.flush()
        return True
