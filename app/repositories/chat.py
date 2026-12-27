"""Persistent agent-session and tool-trace operations."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

_CREATE_SESSION = text(
    """
    INSERT INTO agent_sessions (user_id)
    VALUES (:user_id)
    RETURNING id::text AS session_id, state, version
    """
)

_GET_SESSION = text(
    """
    SELECT id::text AS session_id, state, version
    FROM agent_sessions
    WHERE id = :session_id AND user_id = :user_id
    FOR UPDATE
    """
)

_SAVE_SESSION = text(
    """
    UPDATE agent_sessions
    SET state = CAST(:state AS JSONB),
        version = version + 1
    WHERE id = :session_id
      AND user_id = :user_id
      AND version = :version
    RETURNING version
    """
)

_INSERT_TOOL_LOG = text(
    """
    INSERT INTO agent_tool_logs (
        user_id, session_id, tool_name, arguments, result_summary, success, duration_ms
    )
    VALUES (
        :user_id, :session_id, :tool_name,
        CAST(:arguments AS JSONB), CAST(:result_summary AS JSONB),
        :success, :duration_ms
    )
    """
)


def load_or_create_session(
    session: Session, *, user_id: int, session_id: str | None
) -> Mapping[str, Any] | None:
    with session.begin():
        if session_id is None:
            row = (
                session.execute(_CREATE_SESSION, {"user_id": user_id})
                .mappings()
                .one_or_none()
            )
        else:
            row = (
                session.execute(
                    _GET_SESSION,
                    {"session_id": session_id, "user_id": user_id},
                )
                .mappings()
                .one_or_none()
            )
    return row


def save_turn(
    session: Session,
    *,
    user_id: int,
    session_id: str,
    version: int,
    state: Mapping[str, Any],
    tool_logs: Sequence[Mapping[str, Any]],
) -> bool:
    """Save conversation state and traces atomically if its version is current."""
    with session.begin():
        updated = (
            session.execute(
                _SAVE_SESSION,
                {
                    "session_id": session_id,
                    "user_id": user_id,
                    "version": version,
                    "state": json.dumps(state, ensure_ascii=False),
                },
            )
            .mappings()
            .one_or_none()
        )
        if updated is None:
            return False
        for log in tool_logs:
            session.execute(
                _INSERT_TOOL_LOG,
                {
                    "user_id": user_id,
                    "session_id": session_id,
                    "tool_name": log["tool_name"],
                    "arguments": json.dumps(log["arguments"], ensure_ascii=False),
                    "result_summary": json.dumps(
                        log["result_summary"], ensure_ascii=False
                    ),
                    "success": log["success"],
                    "duration_ms": log["duration_ms"],
                },
            )
    return True
