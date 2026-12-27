"""HTTP contracts for Genie chat."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: StrictStr = Field(min_length=1, max_length=4000)
    session_id: StrictStr | None = Field(default=None, min_length=36, max_length=36)

    @field_validator("message")
    @classmethod
    def trim_message(cls, value: str) -> str:
        message = value.strip()
        if not message:
            raise ValueError("message cannot be empty")
        return message

    @field_validator("session_id")
    @classmethod
    def validate_session_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            return str(UUID(value))
        except ValueError:
            raise ValueError("session_id must be a UUID") from None


class ChatToolTrace(BaseModel):
    name: str
    arguments: dict[str, Any]
    ok: bool
    duration_ms: int = Field(ge=0)
    summary: str


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    tool_calls: list[ChatToolTrace]
    cart: dict[str, Any] | None
    preview: dict[str, Any] | None
    order: dict[str, Any] | None
