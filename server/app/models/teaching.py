"""One durable teaching configuration per conversation, separate from chat history."""

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, Index, JSON, String, false
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.agent import utc_now


class TeachingSessionRecord(Base):
    __tablename__ = "teaching_session_states"
    __table_args__ = (
        Index("ix_teaching_sessions_client", "client_id"),
        CheckConstraint("completed_turns >= 0", name="ck_teaching_turns_nonnegative"),
        CheckConstraint("state_version >= 1", name="ck_teaching_version_positive"),
        CheckConstraint("current_item_index >= 0", name="ck_teaching_item_index_nonnegative"),
        CheckConstraint("consecutive_errors >= 0", name="ck_teaching_errors_nonnegative"),
    )

    session_id: Mapped[str] = mapped_column(
        ForeignKey("sessions.id", ondelete="CASCADE"), primary_key=True
    )  # 一个对话最多一份教学配置，不复制 Message
    client_id: Mapped[str] = mapped_column(String(64))  # 数据隔离作用域
    course_id: Mapped[str] = mapped_column(String(64))  # CourseCatalog 中的课程 ID
    lesson_id: Mapped[str] = mapped_column(String(64))  # 课程声明的课节 ID
    course_version: Mapped[str] = mapped_column(String(64))  # 绑定时脚本原始字节的 SHA256
    expression_policy: Mapped[str] = mapped_column(String(32), default="joint_llm", server_default="joint_llm")
    current_stage: Mapped[str] = mapped_column(String(32), default="intro", server_default="intro")
    current_item_index: Mapped[int] = mapped_column(default=0, server_default="0")
    consecutive_errors: Mapped[int] = mapped_column(default=0, server_default="0")
    lesson_completed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    completed_turns: Mapped[int] = mapped_column(default=0, server_default="0")  # 已提交教学轮数，不代表掌握程度
    state_version: Mapped[int] = mapped_column(default=1, server_default="1")  # 预留乐观并发版本，后续更新时递增
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(default=utc_now, onupdate=utc_now)


class TeachingPresentationRecord(Base):
    __tablename__ = "teaching_presentations"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    client_id: Mapped[str] = mapped_column(String(64))
    course_id: Mapped[str] = mapped_column(String(64))
    lesson_id: Mapped[str] = mapped_column(String(64))
    course_version: Mapped[str] = mapped_column(String(64))
    schema_version: Mapped[int]
    avatar: Mapped[dict[str, object]] = mapped_column(JSON)
    fallback_reason: Mapped[str | None] = mapped_column(String(64))
    expression_policy: Mapped[str] = mapped_column(String(32), default="joint_llm", server_default="joint_llm")
    policy_reason: Mapped[str | None] = mapped_column(String(64), default=None)
    # 独立情绪识别与情感教学意图审计列；非 adaptive 策略保持 NULL，便于科研组间对比。
    emotion_label: Mapped[str | None] = mapped_column(String(32), default=None)
    emotion_confidence: Mapped[float | None] = mapped_column(Float, default=None)
    emotion_latency_ms: Mapped[int | None] = mapped_column(default=None)
    affective_intent: Mapped[str | None] = mapped_column(String(64), default=None)
