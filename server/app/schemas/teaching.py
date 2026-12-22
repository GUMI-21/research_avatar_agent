"""English-led kana course selection and structured model output contracts."""

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

from app.schemas.avatar import AvatarControl, avatar_command_id

_COURSE_ID = r"^[a-z][a-z0-9_-]{0,63}$"

ExpressionPolicyMode = Literal["joint_llm", "neutral", "rule_based", "adaptive"]
TeachingStage = Literal["intro", "demo", "practice", "feedback", "review"]
DEFAULT_TEACHING_STAGES: tuple[TeachingStage, ...] = (
    "intro", "demo", "practice", "feedback", "review",
)


class LessonTemplate(BaseModel):
    """Structured, editable per-lesson teaching template parsed from course metadata."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    lesson_id: str = Field(pattern=_COURSE_ID)
    title: str = Field(min_length=1, max_length=120)
    stages: tuple[TeachingStage, ...] = Field(
        default=DEFAULT_TEACHING_STAGES, min_length=1, max_length=10,
    )
    items: tuple[str, ...] = Field(default=(), max_length=50)
    # strict=True 禁止 bool 或字符串隐式转为整型配置值。
    max_hints_per_item: int = Field(default=2, ge=0, le=10, strict=True)
    # 仅作模板参考轮次节奏，不替代服务端显式进度推进与完成判定。
    completion_turns_target: int = Field(default=6, ge=1, le=50, strict=True)

    @field_validator("stages", mode="before")
    @classmethod
    def require_stage_sequence(cls, value: object) -> object:
        # 拒绝单个字符串或映射被隐式迭代成字符序列。
        if not isinstance(value, (list, tuple)):
            raise ValueError("Lesson template stages must be a sequence")
        return value

    @field_validator("stages")
    @classmethod
    def require_unique_stages(cls, value: tuple[TeachingStage, ...]) -> tuple[TeachingStage, ...]:
        if len(set(value)) != len(value):
            raise ValueError("Lesson template stages must not contain duplicates")
        return value

    @field_validator("items", mode="before")
    @classmethod
    def validate_items(cls, value: object) -> tuple[str, ...]:
        if not isinstance(value, (list, tuple)):
            raise ValueError("Lesson template items must be a sequence of strings")
        normalized: list[str] = []
        for entry in value:
            if not isinstance(entry, str):
                raise ValueError("Lesson template item must be a string")
            cleaned = entry.strip()
            if not 1 <= len(cleaned) <= 80:
                raise ValueError("Lesson template item must be 1..80 non-blank characters")
            normalized.append(cleaned)
        return tuple(normalized)


class CourseSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    # IDs resolve through a server-owned catalog, never directly as file paths.
    course_id: str = Field(default="gojuon-en", pattern=_COURSE_ID)
    lesson_id: str = Field(default="hiragana-vowels", pattern=_COURSE_ID)
    instruction_language: Literal["en"] = "en"
    target_language: Literal["ja"] = "ja"
    # 旧客户端省略该字段时默认走 joint_llm，保持完全向后兼容。
    expression_policy: ExpressionPolicyMode = "joint_llm"


class CourseRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str
    lesson_ids: tuple[str, ...]
    # 仅暴露结构化课节模板摘要，不泄露 Markdown 脚本正文或磁盘路径。
    lesson_templates: tuple[LessonTemplate, ...] = ()
    version_hash: str
    instruction_language: Literal["en"]
    target_language: Literal["ja"]


class CourseListResponse(BaseModel):
    courses: list[CourseRead]


class TeachingSessionRead(CourseSelection):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    session_id: str
    course_version: str
    current_stage: TeachingStage = "intro"
    current_item_index: int = 0
    consecutive_errors: int = 0
    lesson_completed: bool = False
    completed_turns: int
    state_version: int
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def normalize_utc(cls, value: datetime) -> datetime:
        # 写入使用 utc_now；SQLite 读回无时区，避免创建/查询响应格式不同。
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


class TeachingTurn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    schema_version: Literal[1] = 1
    reply: str = Field(min_length=1, max_length=10_000)
    avatar: AvatarControl = Field(default_factory=AvatarControl)


class TeachingChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    session_id: str = Field(min_length=1, max_length=36)
    message: str = Field(min_length=1, max_length=10_000)


class TeachingChatResponse(TeachingTurn):
    # HTTP 结果必须来自完整的成功事件，不能用默认值补造缺失的呈现结果。
    schema_version: Literal[1] = Field(...)
    avatar: AvatarControl = Field(...)
    session_id: str
    run_id: str
    fallback_reason: Literal["invalid_avatar"] | None = Field(...)
    expression_policy: ExpressionPolicyMode = "joint_llm"
    policy_reason: str | None = None
    emotion_label: str | None = None
    emotion_confidence: float | None = None
    emotion_latency_ms: int | None = None
    affective_intent: str | None = None


class TeachingPresentationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    run_id: str
    course_id: str
    lesson_id: str
    course_version: str
    schema_version: Literal[1]
    avatar: AvatarControl
    fallback_reason: Literal["invalid_avatar"] | None
    expression_policy: ExpressionPolicyMode = "joint_llm"
    policy_reason: str | None = None
    emotion_label: str | None = None
    emotion_confidence: float | None = None
    emotion_latency_ms: int | None = None
    affective_intent: str | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def command_id(self) -> str:
        return avatar_command_id(self.run_id)
