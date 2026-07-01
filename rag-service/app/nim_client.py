"""NVIDIA NIM 用戶端：embedding / rerank / chat，皆走 NIM 的 OpenAI 相容端點。

刻意用 httpx 直打而不用 openai SDK，因為 NV-EmbedQA 需要 `input_type`、
rerank 走的是非 OpenAI 標準的 /ranking 端點，直打比較好掌控。
"""
from __future__ import annotations

import logging
import time

import httpx

from . import config

log = logging.getLogger("nim")

_HEADERS = {
    "Authorization": f"Bearer {config.NIM_API_KEY}",
    "Accept": "application/json",
}

# NIM 雲端端點實測會：(a) 隨機回 5xx（伺服器不穩，約 1/4），(b) 量大時回 429（速率限制）。
# 兩者都重試。429 優先採用伺服器給的 Retry-After。其餘 4xx 是我方請求錯，立即拋出。
_MAX_ATTEMPTS = 8
_BACKOFF_BASE = 1.6
_MAX_BACKOFF = 30.0


def _client() -> httpx.Client:
    return httpx.Client(timeout=60.0, headers=_HEADERS)


def _post(url: str, payload: dict) -> dict:
    name = url.rsplit("/", 1)[-1]
    last_exc: Exception | None = None
    for attempt in range(_MAX_ATTEMPTS):
        wait = min(_BACKOFF_BASE ** attempt, _MAX_BACKOFF)
        try:
            with _client() as c:
                r = c.post(url, json=payload)
            if r.status_code == 200:
                return r.json()
            if r.status_code != 429 and r.status_code < 500:
                r.raise_for_status()      # 非 429 的 4xx：請求本身的錯，別重試
            # 可重試：429（速率）或 5xx（伺服器不穩）
            if r.status_code == 429:
                retry_after = r.headers.get("Retry-After")
                if retry_after:
                    wait = min(float(retry_after), _MAX_BACKOFF)
                log.warning("NIM 速率限制(429)，等 %.1fs 重試：%s", wait, name)
            else:
                log.warning("NIM %d，第 %d 次重試：%s", r.status_code, attempt + 1, name)
            last_exc = httpx.HTTPStatusError(
                f"{r.status_code} {r.text[:160]}", request=r.request, response=r
            )
        except httpx.TransportError as e:   # 連線層錯誤也重試
            last_exc = e
            log.warning("NIM 連線錯誤，第 %d 次重試：%s", attempt + 1, name)
        if attempt < _MAX_ATTEMPTS - 1:
            time.sleep(wait)
    raise last_exc  # type: ignore[misc]


def embed(texts: list[str], input_type: str) -> list[list[float]]:
    """input_type: 'passage'(建索引) 或 'query'(查詢)。NV-EmbedQA 兩者向量不同。"""
    data = _post(
        f"{config.NIM_BASE_URL}/embeddings",
        {
            "model": config.NIM_EMBED_MODEL,
            "input": texts,
            "input_type": input_type,
            "truncate": "END",
            "encoding_format": "float",
        },
    )["data"]
    # 依 index 排序，確保和輸入順序對齊
    return [d["embedding"] for d in sorted(data, key=lambda d: d["index"])]


def rerank(query: str, passages: list[str]) -> list[tuple[int, float]]:
    """回傳 [(原始passage索引, 分數)]，分數高在前。端點不通時拋例外由上層降級。"""
    rankings = _post(
        f"{config.NIM_BASE_URL}/ranking",
        {
            "model": config.NIM_RERANK_MODEL,
            "query": {"text": query},
            "passages": [{"text": p} for p in passages],
            "truncate": "END",
        },
    )["rankings"]
    return [(item["index"], item.get("logit", item.get("score", 0.0))) for item in rankings]


def chat(messages: list[dict], temperature: float = 0.2, max_tokens: int = 1024) -> str:
    data = _post(
        f"{config.NIM_BASE_URL}/chat/completions",
        {
            "model": config.NIM_CHAT_MODEL,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        },
    )
    return data["choices"][0]["message"]["content"]
