# -*- coding: utf-8 -*-
"""consult 端点: AI 对话 + SSE 实时事件流。

路由:
- POST /api/consult/send          → 发送消息, 返回 session_id
- GET  /api/consult/stream/{sid}  → SSE 实时推送 token/tool_call/done
- POST /api/consult/compact       → 手动触发上下文压缩
"""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..schemas import ok
from ..schemas.consult import ConsultSendRequest, ConsultSendResponse, ConsultCompactResponse
from ..security import get_current_user

router = APIRouter(prefix="/api/consult", tags=["consult"])


@router.post("/send")
async def send_message(
    body: ConsultSendRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """发送用户消息, 触发 pi_agent 处理, 返回 session_id。

    同一用户同时只能有一个 session 在跑, 第二个请求排队等待。
    """
    from Agent.consult import send_message as _send

    message = body.message.strip()
    if not message:
        raise HTTPException(status_code=422, detail="message 不能为空")

    session_id = await _send(db=db, username=user.username, message=message)
    return ok(ConsultSendResponse(session_id=session_id))


@router.get("/stream/{session_id}")
async def stream_events(
    session_id: str,
    request: Request,
    user: User = Depends(get_current_user),
):
    """SSE 实时事件流: 推送 token / tool_call / compaction / done / error。

    前端用 sse.js 的 streamEvents() 连接此端点。
    """
    from Agent.consult import stream_events as _stream, _active, _get_condition

    # 等待 session 激活（POST /send 已标记 _active）
    cond = _get_condition(user.username)
    waited = 0
    async with cond:
        while user.username not in _active or _active[user.username].session_id != session_id:
            if waited >= 30:
                raise HTTPException(status_code=404, detail="session 未找到或已超时")
            try:
                await asyncio.wait_for(cond.wait(), timeout=1.0)
            except asyncio.TimeoutError:
                waited += 1

    async def event_generator():
        try:
            async for sse_str in _stream(
                username=user.username,
                session_id=session_id,
            ):
                if await request.is_disconnected():
                    return
                yield sse_str
        except asyncio.CancelledError:
            pass

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/compact")
async def compact_context(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """手动触发上下文压缩 (用户输入 /compact 时前端调用)。"""
    from Agent.consult import compact as _compact, _load_conversation

    await _compact(db=db, username=user.username)

    conv = _load_conversation(db, username=user.username)
    tokens = conv["compressed_token_count"] if conv else 0
    return ok(ConsultCompactResponse(compressed_tokens=tokens))
