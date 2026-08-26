# -*- coding: utf-8 -*-
"""ConsultManager: AI 对话核心逻辑 (pi_agent 交互、上下文管理、SSE 事件流)。

职责:
- 每用户单 session 并发控制（Condition 锁）
- 从 DB 加载/恢复 pi_agent session tree
- 调用 pi_agent.stream() 并桥接事件到 SSE
- raw_context 追加写入（从不压缩）
- compressed_context 追加写入 + 压缩触发（80% 阈值或 /compact）
- pi_agent 配置从 PG system_settings(key="llm") 读取
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncGenerator, Dict, List, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# ── pi_agent 延迟导入 (进程启动后加载) ────────────────────────────
_pi_agent = None


def _get_pi_agent():
    global _pi_agent
    if _pi_agent is None:
        import pi_agent
        _pi_agent = pi_agent
    return _pi_agent


# ── 常量 ─────────────────────────────────────────────────────────
_CONTEXT_WINDOW = 256_000          # 256k token 上下文窗口
_COMPACT_THRESHOLD = 0.80          # 80% 触发自动压缩
_PROMPT_DIR = str(Path(__file__).resolve().parent / "prompts")
_COMPACT_CMD = "/compact"          # 手动压缩指令


# ── 数据结构 ─────────────────────────────────────────────────────
@dataclass
class SessionInfo:
    """活跃 session 的运行时状态。"""
    session_id: str
    username: str
    message: str                        # 待处理的用户消息


# ── 全局状态 ─────────────────────────────────────────────────────
_user_locks: Dict[str, asyncio.Condition] = {}
_active: Dict[str, SessionInfo] = {}
_agent = None                        # 全局单例 Agent
_sessions: Dict[str, Any] = {}       # pi_agent sessions 字典 (调用方持有, agent 同步回写)


# ── 配置读取 ─────────────────────────────────────────────────────
def _read_llm_config() -> Dict[str, Any]:
    """从 PG system_settings(key="llm") 读取 LLM 配置。"""
    from Services.App.db import SessionLocal
    from Services.App.models import SystemSetting

    with SessionLocal() as session:
        row = session.get(SystemSetting, "llm")
        if row is None:
            raise RuntimeError("LLM 配置缺失 (system_settings key='llm')")
        cfg = row.value or {}

    for key in ("base_url", "api_key", "model_id"):
        if not cfg.get(key):
            raise RuntimeError(f"LLM 配置缺少必填字段: {key}")
    return cfg


def _load_all_sessions() -> Dict[str, Any]:
    """从 PG 加载所有用户的 LLM 用上下文, 构造 pi_agent sessions 字典。"""
    from Services.App.db import SessionLocal
    from Services.App.models import AIConversation

    sessions: Dict[str, Any] = {}
    with SessionLocal() as db:
        rows = db.query(AIConversation).all()
        for row in rows:
            ctx = row.compressed_context or {}
            if ctx:
                sessions[row.session_id] = ctx
    return sessions


def _get_or_create_agent():
    """获取或创建全局单例 pi_agent Agent。"""
    global _agent, _sessions
    if _agent is not None:
        return _agent

    pi = _get_pi_agent()
    cfg = _read_llm_config()
    _sessions = _load_all_sessions()

    _agent = pi.create_agent(
        api_key=str(cfg["api_key"]),
        model=str(cfg["model_id"]),
        base_url=str(cfg["base_url"]),
        log_level=pi.LogLevel.INFO,
        max_turns=50,
        max_retries=5,
        context_window=_CONTEXT_WINDOW,
        system_main=os.path.join(_PROMPT_DIR, "system_main.md"),
        compaction_system=os.path.join(_PROMPT_DIR, "compaction_system.md"),
        compaction_initial=os.path.join(_PROMPT_DIR, "compaction_initial.md"),
        compaction_update=os.path.join(_PROMPT_DIR, "compaction_update.md"),
        compaction_turn_prefix=os.path.join(_PROMPT_DIR, "compaction_turn_prefix.md"),
        tool_guidelines_dir=os.path.join(_PROMPT_DIR, "tool_guidelines"),
        sessions=_sessions,
    )
    return _agent


# ── DB 操作 ──────────────────────────────────────────────────────
def _load_conversation(db: Session, username: str) -> Optional[dict]:
    """从 ai_conversations 加载用户的对话记录。"""
    from Services.App.models import AIConversation
    row = db.query(AIConversation).filter_by(username=username).first()
    if row is None:
        return None
    return {
        "session_id": row.session_id,
        "model": row.model,
        "system_prompt": row.system_prompt,
        "raw_context": row.raw_context or {},
        "compressed_context": row.compressed_context or {},
        "token_count": row.token_count or 0,
        "compressed_token_count": row.compressed_token_count or 0,
    }


def _save_conversation(
    db: Session,
    username: str,
    session_id: str,
    raw_context: dict,
    compressed_context: dict,
    token_count: int = 0,
    compressed_token_count: int = 0,
    model: str = "",
    system_prompt: str = "",
) -> None:
    """创建或更新 ai_conversations 记录。"""
    from Services.App.models import AIConversation

    row = db.query(AIConversation).filter_by(username=username).first()
    if row is None:
        row = AIConversation(
            username=username,
            session_id=session_id,
            model=model,
            system_prompt=system_prompt,
            raw_context=raw_context,
            compressed_context=compressed_context,
            token_count=token_count,
            compressed_token_count=compressed_token_count,
        )
        db.add(row)
    else:
        row.session_id = session_id
        row.raw_context = raw_context
        row.compressed_context = compressed_context
        row.token_count = token_count
        row.compressed_token_count = compressed_token_count
        if model:
            row.model = model
        if system_prompt:
            row.system_prompt = system_prompt
    db.commit()


def _estimate_tokens(text: str) -> int:
    """粗略 token 估算: 英文≈4字符/token, 中文≈2字符/token。"""
    return len(text) // 3


def _entry_content(entry: dict) -> str:
    """从 entry 中提取消息文本 (兼容旧结构 entry.content / 新结构 message.content)。"""
    if not isinstance(entry, dict):
        return ""
    content = entry.get("content")
    if isinstance(content, str):
        return content
    msg = entry.get("message") or {}
    if isinstance(msg, dict):
        c = msg.get("content")
        if isinstance(c, str):
            return c
    return ""


def _session_token_stats(tree: dict) -> dict:
    """汇总会话 token 统计。

    与 pi_agent 0.1.9 `analyze_compaction` 口径对齐: 取当前活跃分支
    **最新一条 assistant 的 usage.input_tokens** 作为真实当前上下文
    (该值 = 系统提示词 + 全部历史 + 工具定义 + 本轮, 天然含完整历史)。

    返回:
      current_input  - 真实当前上下文 (最新 assistant input_tokens; 无则回退字符估算)
      sum_input      - 历史所有 assistant input_tokens 之和 (诊断用)
      estimate       - 字符粗略估算 (兼容/诊断用)
      compactions    - 已压缩次数
    """
    entries = tree.get("entries", []) or []
    compactions = tree.get("compactions", []) or []

    latest_input = 0
    sum_input = 0
    estimate = 0
    for entry in entries:
        usage = (entry or {}).get("usage") or {}
        it = int(usage.get("input_tokens") or 0)
        if it > 0:
            sum_input += it
            latest_input = it  # 倒序遍历即可拿到最新一条
        estimate += _estimate_tokens(_entry_content(entry))

    # compaction summary 字符估算
    for comp in compactions:
        if isinstance(comp, dict):
            summary = comp.get("summary", "")
            if isinstance(summary, str):
                estimate += _estimate_tokens(summary)

    if latest_input > 0:
        current_input = latest_input
    else:
        current_input = estimate

    return {
        "current_input": current_input,
        "sum_input": sum_input,
        "estimate": estimate,
        "compactions": len(compactions),
    }


def _count_tree_tokens(tree: dict) -> int:
    """兼容旧调用: 返回真实当前上下文 token (pi_agent 0.1.9 口径)。"""
    return _session_token_stats(tree)["current_input"]


# ── 核心 API ─────────────────────────────────────────────────────
def _get_condition(username: str) -> asyncio.Condition:
    """获取或创建用户的并发锁。"""
    if username not in _user_locks:
        _user_locks[username] = asyncio.Condition()
    return _user_locks[username]


async def send_message(db: Session, username: str, message: str) -> str:
    """处理用户消息，返回 session_id。

    同一用户同时只能有一个 session 在跑，第二个请求排队等待。
    只负责创建/恢复 session 并标记活跃, 实际 pi_agent 调用在 stream_events 中。
    """
    cond = _get_condition(username)
    async with cond:
        # 等待该用户上一个请求完成
        while username in _active:
            await cond.wait()

        pi = _get_pi_agent()
        agent = _get_or_create_agent()

        # 加载或创建 session
        conv = _load_conversation(db, username)
        if conv and conv["session_id"] in _sessions:
            # session 已在 pi_agent 内存中, 直接获取
            session = agent.get_session(conv["session_id"])
            if session is None:
                # 不在内存中, 用已有 id 重新创建
                session = agent.create_session(
                    session_id=conv["session_id"],
                    output_mode=pi.OutputMode.FULL_DEBUG,
                )
        else:
            # 新用户或 session 不在内存中
            if conv and conv["session_id"]:
                session_id = conv["session_id"]
            else:
                session_id = f"consult-{username}-{int(time.time())}"
            session = agent.create_session(
                session_id=session_id,
                output_mode=pi.OutputMode.FULL_DEBUG,
            )

        # 标记为活跃
        _active[username] = SessionInfo(
            session_id=session.session_id,
            username=username,
            message=message,
        )

        return session.session_id


async def stream_events(
    username: str,
    session_id: str,
) -> AsyncGenerator[str, None]:
    """处理消息并通过 SSE 推送事件。

    从 _active 中读取 message, 调用 pi_agent.stream() (run_async + events 并发),
    桥接事件到 SSE。
    """
    info = _active.get(username)
    if info is None or info.session_id != session_id:
        yield _sse_event("error", {"message": "session 未激活"})
        return

    message = info.message
    pi = _get_pi_agent()
    agent = _get_or_create_agent()
    session = agent.get_session(session_id)

    if session is None:
        yield _sse_event("error", {"message": "session 不存在"})
        return

    try:
        logger.info("[consult] stream_events 开始: user=%s sid=%s msg=%s", username, session_id, message[:50])

        # pi_agent v0.1.7: stream() 一步完成 run_async + events 并发
        event_count = 0
        async for event in agent.stream(session_id, message, timeout=300.0):
            etype = event.event_type
            event_count += 1
            logger.info("[consult] event: type=%s sid=%s", etype, session_id)

            if etype == "stream_token":
                yield _sse_event("token", {"content": event.content or ""})

            elif etype == "tool_call_start":
                yield _sse_event("tool_call", {
                    "tool_name": event.tool_name or "",
                    "tool_call_id": event.tool_call_id or "",
                    "phase": "start",
                })

            elif etype == "tool_call_end":
                yield _sse_event("tool_call", {
                    "tool_call_id": event.tool_call_id or "",
                    "phase": "end",
                })

            elif etype == "compaction_end":
                yield _sse_event("compaction", {
                    "summary": event.summary or "",
                })

            elif etype == "debug":
                # FULL_DEBUG 下 error 级 debug 事件始终返回: 转发 LLM 失败原因
                if getattr(event, "level", None) == "error":
                    yield _sse_event("error", {
                        "message": event.debug_message or "LLM 处理异常",
                    })

            elif etype == "agent_end":
                break

        logger.info("[consult] events 消费完毕, event_count=%d, sid=%s", event_count, session_id)
        await _finalize_session(username, session_id)
        yield _sse_event("done", {})

    except Exception as exc:
        logger.exception("[consult] stream_events 异常: sid=%s err=%s", session_id, exc)
        yield _sse_event("error", {"message": str(exc)})
    finally:
        logger.info("[consult] stream_events 结束: sid=%s", session_id)
        # 释放活跃锁
        cond = _get_condition(username)
        async with cond:
            _active.pop(username, None)
            cond.notify_all()


async def _finalize_session(username: str, session_id: str) -> None:
    """LLM 回答完成后，从 pi_agent sessions 字典同步到 DB。

    raw_context: 追加写入, 从不压缩 (完整 session tree)。
    compressed_context: pi_agent 已内部压缩, 直接存储压缩后版本。
    """
    from Services.App.db import SessionLocal

    # pi_agent stream 完成后, session tree 已同步回 _sessions 字典
    tree = _sessions.get(session_id)
    if tree is None:
        logger.warning("[consult] _finalize_session: session %s 不在内存中", session_id)
        return

    # raw_context: 完整 session tree, 从不压缩
    raw_context = dict(tree)

    # compressed_context: pi_agent 内部已做 compaction, 直接用
    compressed_context = dict(tree)

    # token 统计 (与 pi_agent 0.1.9 压缩判定同口径: 最新 assistant input_tokens)
    stats = _session_token_stats(tree)
    total_tokens = stats["current_input"]
    compressed_tokens = total_tokens

    logger.info(
        "[consult] token 统计 sid=%s current_input=%d sum_input=%d estimate=%d compactions=%d",
        session_id,
        stats["current_input"],
        stats["sum_input"],
        stats["estimate"],
        stats["compactions"],
    )

    # 如果 pi_agent 未自动压缩但 token 超阈值, 手动标记
    if total_tokens > _CONTEXT_WINDOW * _COMPACT_THRESHOLD:
        logger.info(
            "[consult] session %s token=%d 超过阈值 %.0f, pi_agent 应已自动压缩",
            session_id, total_tokens, _CONTEXT_WINDOW * _COMPACT_THRESHOLD,
        )

    # 写入 DB
    with SessionLocal() as db:
        _save_conversation(
            db=db,
            username=username,
            session_id=session_id,
            raw_context=raw_context,
            compressed_context=compressed_context,
            token_count=total_tokens,
            compressed_token_count=compressed_tokens,
        )


async def compact(db: Session, username: str) -> None:
    """手动触发压缩（用户输入 /compact 时调用）。

    发送 /compact 消息给 pi_agent, 让其执行 compaction。
    """
    cond = _get_condition(username)
    async with cond:
        while username in _active:
            await cond.wait()

        agent = _get_or_create_agent()
        conv = _load_conversation(db, username)
        if not conv:
            return

        session_id = conv["session_id"]
        session = agent.get_session(session_id)
        if session is None:
            return

        _active[username] = SessionInfo(
            session_id=session_id,
            username=username,
            message=_COMPACT_CMD,
        )

    # 在锁外执行压缩 (stream_events 会处理)
    try:
        # 使用 stream() 并发模式
        async for event in agent.stream(session_id, _COMPACT_CMD, timeout=60.0):
            pass  # 消费所有事件直到 agent_end
        await _finalize_session(username, session_id)
    except Exception as exc:
        logger.exception("[consult] compact 异常: %s", exc)
    finally:
        cond = _get_condition(username)
        async with cond:
            _active.pop(username, None)
            cond.notify_all()


# ── SSE 格式 ─────────────────────────────────────────────────────
def _sse_event(event: str, data: dict) -> str:
    """格式化为 SSE 字符串。"""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
