# -*- coding: utf-8 -*-
"""consult 相关 Pydantic schema: 请求/响应模型。"""
from __future__ import annotations

from pydantic import BaseModel, Field


class ConsultSendRequest(BaseModel):
    """POST /api/consult/send 请求体。"""
    message: str = Field(min_length=1, max_length=32000)


class ConsultSendResponse(BaseModel):
    """POST /api/consult/send 响应体。"""
    session_id: str


class ConsultCompactResponse(BaseModel):
    """POST /api/consult/compact 响应体。"""
    compressed_tokens: int
