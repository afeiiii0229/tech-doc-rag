"""檢索：向量召回 → (可選) NIM rerank → 回傳帶來源的片段。"""
from __future__ import annotations

import logging

from qdrant_client import QdrantClient

from . import config, nim_client

log = logging.getLogger("retrieval")


def search(query: str, top_k: int | None = None) -> list[dict]:
    final_k = top_k or config.RERANK_TOP_K
    client = QdrantClient(url=config.QDRANT_URL)

    qvec = nim_client.embed([query], input_type="query")[0]
    hits = client.query_points(
        collection_name=config.QDRANT_COLLECTION,
        query=qvec,
        limit=config.SEARCH_TOP_K,
        with_payload=True,
    ).points

    candidates = [
        {
            "text": h.payload["text"],
            "source": h.payload["source"],
            "page": h.payload["page"],
            "vector_score": h.score,
        }
        for h in hits
    ]
    if not candidates:
        return []

    if config.RERANK_ENABLED:
        try:
            ranked = nim_client.rerank(query, [c["text"] for c in candidates])
            reordered = []
            for idx, score in ranked:
                c = dict(candidates[idx])
                c["rerank_score"] = score
                reordered.append(c)
            candidates = reordered
        except Exception as e:  # rerank 端點不通就降級用向量分數，不讓整條掛掉
            log.warning("rerank 失敗，改用向量分數排序：%s", e)

    return candidates[:final_k]
