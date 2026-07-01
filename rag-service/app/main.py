"""RAG service HTTP API。

職責邊界：本服務只做「索引 + 檢索」，並附帶一個 /answer 方便不靠 OpenClaw 也能
端到端測試。正式問答時，生成由 OpenClaw 端的 Nemotron 負責，它呼叫 /search 取片段。
"""
from __future__ import annotations

from fastapi import FastAPI
from pydantic import BaseModel

from . import config, ingest, nim_client, retrieval

app = FastAPI(title="tech-doc RAG service")


class SearchReq(BaseModel):
    query: str
    top_k: int | None = None


class AnswerReq(BaseModel):
    query: str


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "collection": config.QDRANT_COLLECTION}


@app.post("/parse")
def parse_endpoint(force: bool = False) -> dict:
    """階段一：Docling 解析 /data 下 PDF，切塊存快取。已有快取會跳過，force=true 強制重解析。"""
    return ingest.parse_all(force=force)


@app.post("/embed")
def embed_endpoint(recreate: bool = False) -> dict:
    """階段二：讀快取 → embed → 寫 Qdrant。可獨立重跑（冪等）。recreate=true 先清空 collection。"""
    return ingest.embed_all(recreate=recreate)


@app.post("/ingest")
def ingest_endpoint(force_parse: bool = False, recreate: bool = False) -> dict:
    """一鍵：parse（用快取）+ embed。兩階段已拆開，任一偶發失敗不再連累另一個。"""
    return ingest.ingest_all(force_parse=force_parse, recreate=recreate)


@app.post("/search")
def search_endpoint(req: SearchReq) -> dict:
    """純檢索：回傳帶 source/page 的片段，給 OpenClaw 的 agent 組答案用。"""
    return {"results": retrieval.search(req.query, req.top_k)}


_SYSTEM = (
    "你是技術文件助理。只依據提供的【參考片段】回答，"
    "不得臆測；資訊不足就直說。回答後以 [來源: 檔名 p.頁碼] 標註引用。"
)


@app.post("/answer")
def answer_endpoint(req: AnswerReq) -> dict:
    """端到端自測用：檢索 + 由 NIM Nemotron 生成帶引用的答案。"""
    chunks = retrieval.search(req.query)
    if not chunks:
        return {"answer": "索引中找不到相關內容，請先 /ingest 或換個問法。", "sources": []}

    context = "\n\n".join(
        f"[{c['source']} p.{c['page']}]\n{c['text']}" for c in chunks
    )
    answer = nim_client.chat(
        [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": f"【參考片段】\n{context}\n\n【問題】\n{req.query}"},
        ]
    )
    sources = [{"source": c["source"], "page": c["page"]} for c in chunks]
    return {"answer": answer, "sources": sources}
