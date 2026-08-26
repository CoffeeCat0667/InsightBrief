# -*- coding: utf-8 -*-
"""管理面板设置读写: 注册开关 / 非管理员可见选项卡 / LLM 配置同步。"""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional

import requests
from sqlalchemy import select
from sqlalchemy.orm import Session

from Config.config import llm_config
from .models import SystemSetting

logger = logging.getLogger(__name__)

_REGISTRATION_KEY = "registration"
_TABS_KEY = "non_admin_tabs"
_LLM_KEY = "llm"

ALL_TABS = ("articles", "brief", "brief_tasks", "crawl", "sources", "consult")
DEFAULT_NON_ADMIN_TABS = ("articles", "brief", "brief_tasks", "consult")


class LLMProbeError(RuntimeError):
    """LLM 连通性检查失败。"""


def _get_setting(session: Session, key: str) -> Optional[dict]:
    row = session.get(SystemSetting, key)
    return row.value if row is not None else None


def _set_setting(session: Session, key: str, value: dict, description: str = "") -> None:
    row = session.get(SystemSetting, key)
    if row is None:
        session.add(SystemSetting(key=key, value=value, description=description or key))
    else:
        row.value = value
    session.commit()


# ---------------------------------------------------------------- 注册开关
def get_registration_enabled(session: Session) -> bool:
    value = _get_setting(session, _REGISTRATION_KEY)
    return bool((value or {}).get("enabled", True))


def set_registration_enabled(session: Session, enabled: bool) -> bool:
    _set_setting(
        session, _REGISTRATION_KEY, {"enabled": bool(enabled)}, "是否允许公开注册"
    )
    return bool(enabled)


# ---------------------------------------------------------------- 选项卡
def get_non_admin_tabs(session: Session) -> List[str]:
    value = _get_setting(session, _TABS_KEY)
    tabs = (value or {}).get("tabs")
    if tabs is None:
        return list(DEFAULT_NON_ADMIN_TABS)
    return [tab for tab in tabs if tab in ALL_TABS] or list(DEFAULT_NON_ADMIN_TABS)


def set_non_admin_tabs(session: Session, tabs: List[str]) -> List[str]:
    cleaned = [tab for tab in tabs if tab in ALL_TABS]
    _set_setting(session, _TABS_KEY, {"tabs": cleaned}, "非管理员可见选项卡")
    return cleaned


# ---------------------------------------------------------------- LLM 配置
def current_llm_fields() -> Dict[str, str]:
    cfg = llm_config()
    return {
        "base_url": cfg.get("base_url", ""),
        "api_key": cfg.get("api_key", ""),
        "model_id": cfg.get("model_id", ""),
    }


def _probe_once(base_url: str, api_key: str, model_id: str, timeout: float = 15.0) -> None:
    url = f"{base_url.rstrip('/')}/chat/completions"
    try:
        resp = requests.post(
            url,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model_id,
                "messages": [{"role": "user", "content": "ping"}],
                "max_tokens": 1,
            },
            timeout=timeout,
        )
    except requests.exceptions.Timeout as exc:
        raise LLMProbeError(f"连接超时 ({timeout}s): {exc}") from exc
    except requests.exceptions.RequestException as exc:
        raise LLMProbeError(f"连接失败: {exc}") from exc
    if resp.status_code == 200:
        return
    try:
        detail = resp.json()
    except ValueError:
        detail = resp.text[:200]
    raise LLMProbeError(f"LLM 返回 HTTP {resp.status_code}: {str(detail)[:200]}")


def probe_llm(base_url: str, api_key: str, model_id: str) -> None:
    """连通性检查: 成功返回 None, 失败抛 LLMProbeError。"""
    if not base_url or not api_key or not model_id:
        raise LLMProbeError("base_url / api_key / model_id 均不能为空")
    _probe_once(base_url, api_key, model_id)


def write_llm_fields(session: Session, *, base_url: str, api_key: str, model_id: str) -> Dict[str, str]:
    """连通性检查通过后, 写入 PG system_settings (JSON 占位不再写入)。"""
    cfg = {
        "base_url": base_url,
        "api_key": api_key,
        "model_id": model_id,
        "timeout_s": 600,
        "concurrency": 4,
        "quarantine_consecutive": 3,
        "retry": {"attempts": 3, "backoff_s": [1, 2, 4]},
        "operators": {
            "classify": {"max_batch": 20, "categories": ["政治", "经济", "文化", "科技"]},
            "summarize": {"max_tokens": 300},
            "translate_title": {"fallback_translator": True},
            "compose_overview": {"max_tokens": 800},
        },
    }
    _set_setting(
        session,
        _LLM_KEY,
        cfg,
        "LLM 配置 (OpenAI V1 统一接口), 来源管理面板",
    )
    llm_config.cache_clear()
    try:
        from Report.llm import get_llm_provider
        get_llm_provider.cache_clear()
    except Exception:
        logger.warning("无法清理 LLM provider 缓存", exc_info=True)
    return {
        "base_url": base_url,
        "api_key": api_key,
        "model_id": model_id,
    }


def sync_registration_default(session: Session) -> None:
    """启动引导: 无注册设置记录时写入默认开启。"""
    if _get_setting(session, _REGISTRATION_KEY) is None:
        _set_setting(session, _REGISTRATION_KEY, {"enabled": True}, "是否允许公开注册")


# ---------------------------------------------------------------- 日志配置
_LOGGING_KEY = "logging"
_ALLOWED_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
_DEFAULT_LEVEL = "INFO"
_DEFAULT_MAX_MB = 10
_LOG_FILE = os.path.abspath("app.log")


def get_logging_config(session: Session) -> Dict[str, Any]:
    """返回 {level, max_file_size_mb, log_file_path}。"""
    value = _get_setting(session, _LOGGING_KEY)
    return {
        "level": (value or {}).get("level", _DEFAULT_LEVEL),
        "max_file_size_mb": (value or {}).get("max_file_size_mb", _DEFAULT_MAX_MB),
        "log_file_path": _LOG_FILE,
    }


def set_logging_config(session: Session, level: str, max_file_size_mb: int) -> Dict[str, Any]:
    """校验 → 落库 → 返回清理后的配置。"""
    level = level.upper()
    if level not in _ALLOWED_LEVELS:
        raise ValueError(f"无效日志等级: {level}，可选: {', '.join(_ALLOWED_LEVELS)}")
    if not (1 <= max_file_size_mb <= 100):
        raise ValueError("max_file_size_mb 必须在 1~100 之间")
    _set_setting(session, _LOGGING_KEY, {
        "level": level,
        "max_file_size_mb": max_file_size_mb,
    }, "日志配置")
    return {"level": level, "max_file_size_mb": max_file_size_mb, "log_file_path": _LOG_FILE}
