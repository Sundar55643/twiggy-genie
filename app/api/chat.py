"""Authenticated Genie chat endpoint."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.dependencies import authenticated_user_id
from app.config import LLMConfigurationError
from app.db import get_db_session
from app.schemas.chat import ChatRequest, ChatResponse
from app.services.accounts import ProfileNotFoundError
from app.services.chat import (
    ChatSessionNotFoundError,
    ConcurrentChatTurnError,
    LLMProviderError,
    chat_turn,
)

router = APIRouter(prefix="/api", tags=["chat"])


@router.post("/chat", response_model=ChatResponse)
def post_chat(
    request: ChatRequest,
    user_id: Annotated[int, Depends(authenticated_user_id)],
    session: Annotated[Session, Depends(get_db_session)],
) -> ChatResponse:
    try:
        return chat_turn(session, user_id=user_id, request=request)
    except LLMConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from None
    except ChatSessionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None
    except ProfileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None
    except ConcurrentChatTurnError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    except LLMProviderError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from None
    except (SQLAlchemyError, RuntimeError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Genie chat is temporarily unavailable. Please retry.",
        ) from None
