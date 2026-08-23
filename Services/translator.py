# -*- coding: utf-8 -*-
"""翻译服务: 外文新闻转中文 (deep-translator / Google 免费接口)。

连接策略: 直连优先 → 代理兜底 → 降级返回原文。
空代理配置自动跳过代理步骤。
"""
from __future__ import annotations

import logging
import re
from typing import Optional

from Config.config import get_proxy_config, services_config

logger = logging.getLogger(__name__)

_TRANSLATOR_CFG = services_config()["translator"]

_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uF900-\uFAFF]")


def is_chinese(text: str) -> bool:
    """文本是否含中文 (含任一 CJK 扩展字符即视为中文)。"""
    return bool(_CJK_RE.search(text or ""))


def _chunk_paragraphs(text: str, size: int) -> list[str]:
    """按段落累积切块, 避免单次请求文本过长被限流。"""
    paragraphs = [p.strip() for p in re.split(r"\n+", text) if p.strip()]
    chunks: list[str] = []
    current = ""
    for para in paragraphs:
        if len(para) > size:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(para)
        elif len(current) + len(para) > size and current:
            chunks.append(current)
            current = para
        else:
            current = f"{current}\n{para}".strip() if current else para
    if current:
        chunks.append(current)
    return chunks


class Translator:
    """延迟加载 deep_translator, 目标语言固定为简体中文 (配置可调)。

    连接策略: 直连优先 → 代理兜底 → 降级返回原文。
    """

    def __init__(self, chunk_size: int = _TRANSLATOR_CFG["chunk_size"]):
        self._direct_client = None
        self._proxy_client = None
        self._chunk_size = chunk_size
        self._proxy: Optional[dict] = get_proxy_config()

    def _get_direct_client(self):
        """直连客户端 (无代理)。"""
        if self._direct_client is None:
            from deep_translator import GoogleTranslator

            self._direct_client = GoogleTranslator(
                source=_TRANSLATOR_CFG["source"],
                target=_TRANSLATOR_CFG["target"],
            )
        return self._direct_client

    def _get_proxy_client(self):
        """代理客户端; 无代理配置时返回 None。"""
        if self._proxy is None:
            return None
        if self._proxy_client is None:
            from deep_translator import GoogleTranslator

            self._proxy_client = GoogleTranslator(
                source=_TRANSLATOR_CFG["source"],
                target=_TRANSLATOR_CFG["target"],
                proxies=self._proxy,
            )
        return self._proxy_client

    def _do_translate(self, client, text: str) -> str:
        """对单个 client 执行翻译。"""
        if len(text) <= self._chunk_size:
            return client.translate(text)
        return "\n\n".join(
            client.translate(chunk)
            for chunk in _chunk_paragraphs(text, self._chunk_size)
        )

    def translate(self, text: str) -> str:
        """将文本翻译为简体中文; 直连优先, 代理兜底, 均失败则返回原文。"""
        text = (text or "").strip()
        if not text:
            return text

        # 1) 直连优先
        try:
            return self._do_translate(self._get_direct_client(), text)
        except Exception as exc:
            logger.warning("直连翻译失败, 尝试代理: %s", exc)

        # 2) 代理兜底 (无配置则跳过)
        proxy_client = self._get_proxy_client()
        if proxy_client is None:
            logger.warning("翻译失败: 直连不可用且未配置代理, 显示原文")
            return text
        try:
            return self._do_translate(proxy_client, text)
        except Exception as exc:
            logger.warning("代理翻译也失败, 显示原文: %s", exc)
            return text
