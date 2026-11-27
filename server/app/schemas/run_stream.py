"""WebSocket commands and public Agent Run event frames."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, TypeAdapter, field_validator

from app.adapters.agent import RuntimeEventType
from app.schemas.avatar import AvatarControlPayload


class SendMessageCommand(BaseModel):
    type: Literal["send_message"]
    session_id: str = Field(min_length=1, max_length=36)
    content: str = Field(min_length=1, max_length=20_000)
    target_agent_id: str | None = Field(default=None, min_length=1, max_length=36)

    @field_validator("session_id", "content")
    @classmethod
    def strip_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value

    @field_validator("target_agent_id")
    @classmethod
    def strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value


class ResumeRunCommand(BaseModel):
    type: Literal["resume_run"]
    run_id: str = Field(min_length=1, max_length=36)
    after_sequence: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=100)


class PingCommand(BaseModel):
    # Literal 字段只能是固定值
    type: Literal["ping"]
    request_id: str = Field(min_length=1, max_length=64)


class ToolApprovalCommand(BaseModel):
    type: Literal["tool_approval"]
    run_id: str = Field(min_length=1, max_length=36)
    approval_id: str = Field(min_length=1, max_length=36)
    approved: bool

class CancelRunCommand(BaseModel):
    type: Literal["cancel_run"]
    run_id: str = Field(min_length=1, max_length=36)


WorkspaceCommand = Annotated[
    SendMessageCommand | ResumeRunCommand | PingCommand | CancelRunCommand
    | ToolApprovalCommand,
    Field(discriminator="type"),
]
WORKSPACE_COMMAND_ADAPTER = TypeAdapter(WorkspaceCommand)

# 服务端发送给 WebSocket 客户端的统一消息外壳；avatar_control 帧 payload 遵循 AvatarControlPayload
class RunEventFrame(BaseModel):
    type: RuntimeEventType
    run_id: str
    sequence: int | None  # Run 内持久化事件序号；非持久化事件为 None
    payload: dict[str, object]  # 当前事件的具体数据


class WebSocketErrorFrame(BaseModel):
    type: Literal["error"] = "error"
    code: str
    message: str


class ReplayCompleteFrame(BaseModel):
    type: Literal["replay_complete"] = "replay_complete"
    run_id: str
    last_sequence: int
    count: int
    has_more: bool


class PongFrame(BaseModel):
    type: Literal["pong"] = "pong"
    request_id: str


__all__ = [
    "AvatarControlPayload",
    "CancelRunCommand",
    "PingCommand",
    "PongFrame",
    "ReplayCompleteFrame",
    "ResumeRunCommand",
    "RunEventFrame",
    "SendMessageCommand",
    "ToolApprovalCommand",
    "WORKSPACE_COMMAND_ADAPTER",
    "WebSocketErrorFrame",
    "WorkspaceCommand",
]
