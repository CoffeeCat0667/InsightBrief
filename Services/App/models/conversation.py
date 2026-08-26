# -*- coding: utf-8 -*-
"""ai_conversations: 存储 AI 对话原始上下文与压缩上下文。"""
from __future__ import annotations

from typing import Optional

from sqlalchemy import Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin


class AIConversation(TimestampMixin, Base):
    """AI 对话上下文存储。

    每条记录对应一个用户的一个 pi_agent session。
    raw_context 保存完整会话树（entries / compactions / roots / leaf），
    compressed_context 保存经过压缩、小于 LLM 上下文窗口（≤256k token）的版本。
    """

    __tablename__ = "ai_conversations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    session_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    model: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    system_prompt: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    raw_context: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    compressed_context: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    token_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    compressed_token_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
