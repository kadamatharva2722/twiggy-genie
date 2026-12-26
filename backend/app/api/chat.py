from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pymongo.asynchronous.database import AsyncDatabase

from app.agent.loop import stream_chat_turn
from app.agent.multi_order import (
    normalize_queue,
    queue_entry_to_next_order,
    remove_queue_restaurant,
)
from app.api.deps import get_current_user
from app.config import get_settings
from app.db import get_db
from app.errors import AppError, ErrorCode
from app.models.auth import OkResponse, UserResponse
from app.models.chat import (
    ChatRequest,
    ConversationDetailResponse,
    ConversationEnvelope,
    ConversationListResponse,
    ConversationSummary,
    QueueUpdateResponse,
)
from app.rate_limit import rate_limiter
from app.repos import conversations as conv_repo

router = APIRouter(prefix="/api", tags=["chat"])


@router.post("/chat")
async def chat(
    payload: ChatRequest,
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_db),
) -> StreamingResponse:
    settings = get_settings()
    rate_limiter.check("chat", current_user.id, settings.RATE_LIMIT_CHAT_PER_MIN)

    # Validate conversation ownership BEFORE opening the SSE stream so cross-user returns 404.
    if payload.conversation_id is not None:
        existing = await conv_repo.get_conversation_for_user(
            db, current_user.id, payload.conversation_id
        )
        if existing is None:
            raise AppError(ErrorCode.NOT_FOUND, "Conversation not found.", 404)

    stream = stream_chat_turn(
        db,
        current_user,
        message=payload.message,
        conversation_id=payload.conversation_id,
    )
    return StreamingResponse(
        stream,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/conversations", response_model=ConversationListResponse)
async def list_conversations(
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_db),
) -> ConversationListResponse:
    docs = await conv_repo.list_conversations_for_user(db, current_user.id)
    return ConversationListResponse(
        conversations=[
            ConversationSummary(
                id=d["_id"],
                title=d["title"],
                created_at=d["created_at"],
                updated_at=d["updated_at"],
            )
            for d in docs
        ]
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationEnvelope)
async def get_conversation(
    conversation_id: str,
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_db),
) -> ConversationEnvelope:
    doc = await conv_repo.get_conversation_for_user(db, current_user.id, conversation_id)
    if doc is None:
        raise AppError(ErrorCode.NOT_FOUND, "Conversation not found.", 404)
    norm_q = normalize_queue(doc.get("order_queue"), doc.get("next_order"))
    return ConversationEnvelope(
        conversation=ConversationDetailResponse(
            id=doc["_id"],
            title=doc["title"],
            messages=doc.get("messages", []),
            saved_constraints=doc.get("saved_constraints", {}),
            pending_confirmation=doc.get("pending_confirmation"),
            pending_conflict=doc.get("pending_conflict"),
            next_order=queue_entry_to_next_order(norm_q[0]) if norm_q else None,
            order_queue=norm_q,
            created_at=doc["created_at"],
            updated_at=doc["updated_at"],
        )
    )


@router.delete(
    "/conversations/{conversation_id}/queue/{restaurant_id}",
    response_model=QueueUpdateResponse,
)
async def remove_queued_restaurant(
    conversation_id: str,
    restaurant_id: str,
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_db),
) -> QueueUpdateResponse:
    doc = await conv_repo.get_conversation_for_user(db, current_user.id, conversation_id)
    if doc is None:
        raise AppError(ErrorCode.NOT_FOUND, "Conversation not found.", 404)
    cur_q = normalize_queue(doc.get("order_queue"), doc.get("next_order"))
    updated_q = remove_queue_restaurant(cur_q, restaurant_id)
    if len(updated_q) == len(cur_q):
        raise AppError(ErrorCode.NOT_FOUND, "Waiting restaurant not found in queue.", 404)
    new_next = queue_entry_to_next_order(updated_q[0]) if updated_q else None
    await conv_repo.update_conversation_queue(
        db,
        current_user.id,
        conversation_id,
        order_queue=updated_q,
        next_order=new_next,
    )
    return QueueUpdateResponse(order_queue=updated_q, next_order=new_next)


@router.delete("/conversations/{conversation_id}", response_model=OkResponse)
async def delete_conversation(
    conversation_id: str,
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_db),
) -> OkResponse:
    deleted = await conv_repo.delete_conversation_for_user(db, current_user.id, conversation_id)
    if not deleted:
        raise AppError(ErrorCode.NOT_FOUND, "Conversation not found.", 404)
    return OkResponse(ok=True)
