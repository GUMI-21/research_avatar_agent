"""Bounded model-suggested controls, independent of Unity or emotion providers."""

from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.chat import AvatarAction, AvatarCommand, EmotionLabel

# 动作播放允许的投递窗口下限；短动作（如 800ms nod）避免因轻微网络延迟立即过期。
DEFAULT_AVATAR_CONTROL_TTL_MS = 15_000


def avatar_command_id(run_id: str) -> str:
    """Deterministic per-Run command ID shared by WS events, replay and REST queries."""
    return f"avatar:{run_id}"


def _normalize_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _require_int_version(value: object) -> object:
    if type(value) is not int:
        raise ValueError("schema_version must be integer 1")
    return value


class AvatarControl(AvatarCommand):
    # 防止大模型传入额外的字段和NAN
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    expression: EmotionLabel = EmotionLabel.NEUTRAL
    action: AvatarAction = AvatarAction.IDLE
    intensity: float = Field(default=0.0, ge=0.0, le=1.0, strict=True)
    duration_ms: int = Field(default=0, ge=0, le=60_000, strict=True)


class AvatarControlPayload(BaseModel):
    """Durable avatar_control event and JSON preview contract."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    command_id: str = Field(min_length=1, max_length=64)
    avatar: AvatarControl
    fallback_reason: Literal["invalid_avatar"] | None = None
    issued_at: datetime
    expires_at: datetime
    # 重放或超过 expires_at 后，客户端应恢复 expression 状态，跳过过期的一次性 action。
    expired_action_policy: Literal["drop"] = "drop"

    @field_validator("schema_version", mode="before")
    @classmethod
    def require_int_version(cls, value: object) -> object:
        return _require_int_version(value)

    @field_validator("issued_at", "expires_at")
    @classmethod
    def normalize_utc(cls, value: datetime) -> datetime:
        return _normalize_utc(value)


class AvatarPreviewRequest(BaseModel):
    """Validate/map a candidate avatar suggestion without model calls or persistence."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    avatar: object = Field(default_factory=dict)

    @field_validator("schema_version", mode="before")
    @classmethod
    def require_int_version(cls, value: object) -> object:
        return _require_int_version(value)


def build_avatar_control_payload(
    *,
    command_id: str,
    avatar: AvatarControl,
    fallback_reason: Literal["invalid_avatar"] | None = None,
    issued_at: datetime | None = None,
) -> AvatarControlPayload:
    issued = _normalize_utc(issued_at or datetime.now(timezone.utc))
    ttl_ms = max(avatar.duration_ms, DEFAULT_AVATAR_CONTROL_TTL_MS)
    return AvatarControlPayload(
        command_id=command_id,
        avatar=avatar,
        fallback_reason=fallback_reason,
        issued_at=issued,
        expires_at=issued + timedelta(milliseconds=ttl_ms),
    )
