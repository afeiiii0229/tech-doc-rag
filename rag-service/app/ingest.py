"""把 /data 下的 PDF 索引進 Qdrant，拆成兩個獨立階段：

  階段一 parse：Docling 解析 + HybridChunker 切塊 → 存成 /cache/<檔名>.chunks.jsonl
                （慢、CPU 密集，但穩定；落地後不必重跑）
  階段二 embed：讀快取 → NIM 向量化 → 寫 Qdrant
                （快，但 NIM 與 Qdrant 都會偶發斷線，故兩邊都帶重試）

拆開的理由：解析「慢但穩」、embed/寫庫「快但不穩」。綁在一起時，不穩的一出錯就連累
慢的整份重做。拆開後：解析成果不再丟、embed 失敗只重跑 embed、調參數時直接讀快取秒級重建。

Docling 用版面分析 + TableFormer，對 NVOS 這類表格密集手冊比純文字抽取準很多；
模型已在 build 階段預載進 image，執行時不需連外。要再升級（讀圖表、海量文件）才換 nv-ingest。
"""
from __future__ import annotations

import glob
import json
import logging
import os
import time
import uuid

from docling.chunking import HybridChunker
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from qdrant_client import QdrantClient
from qdrant_client.http import models as qm

from . import config, nim_client

log = logging.getLogger("ingest")

# 固定 namespace：point id 由 (來源檔, 塊序號) 決定，重跑 embed 會覆蓋同一筆而非重複插入（冪等）
_NS = uuid.UUID("0d9b2c1e-7d3a-4e8f-9a6b-1c2d3e4f5a6b")


def _build_converter() -> DocumentConverter:
    """數位 PDF（文字可選取）關掉 OCR：避開 RapidOCR 的版本 bug、大幅加速，
    且不影響 TableFormer 表格結構辨識。若日後要吃掃描影像 PDF，再開 do_ocr。"""
    opts = PdfPipelineOptions()
    opts.do_ocr = False
    opts.do_table_structure = True
    opts.table_structure_options.do_cell_matching = True
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)}
    )


# 全域共用，避免每份檔案重建（轉換器與切塊器都吃資源）
_converter = _build_converter()
_chunker = HybridChunker(max_tokens=config.CHUNK_TOKENS, merge_peers=True)


def _pages_of(chunk) -> list[int]:
    """從 chunk 的來源項目抓頁碼（一個塊可能跨頁）。"""
    pages = set()
    for item in getattr(chunk.meta, "doc_items", []):
        for prov in getattr(item, "prov", []):
            if getattr(prov, "page_no", None) is not None:
                pages.add(prov.page_no)
    return sorted(pages)


# ──────────────────────── 階段一：解析 → 快取 ────────────────────────

def _cache_path(source: str) -> str:
    return os.path.join(config.CACHE_DIR, source + ".chunks.jsonl")


def parse_file(path: str, force: bool = False) -> int:
    """解析單一 PDF 並把切塊寫成 jsonl 快取。已存在且非 force 則跳過。回傳塊數。"""
    source = os.path.basename(path)
    cache = _cache_path(source)
    if os.path.exists(cache) and not force:
        with open(cache) as f:
            return sum(1 for _ in f)

    os.makedirs(config.CACHE_DIR, exist_ok=True)
    doc = _converter.convert(path).document
    tmp = cache + ".tmp"
    n = 0
    with open(tmp, "w") as f:
        for ch in _chunker.chunk(doc):
            # contextualize：把章節標題等上下文接進文字，檢索更準
            text = _chunker.contextualize(chunk=ch).strip()
            if not text:
                continue
            pages = _pages_of(ch)
            rec = {
                "text": text,
                "page": pages[0] if pages else 0,   # 引用用首頁
                "pages": pages,                       # 跨頁時保留完整範圍
                "source": source,
                "idx": n,                             # 塊序號，用來算冪等 id
            }
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            n += 1
    os.replace(tmp, cache)  # 原子替換：避免中途崩潰留下半截快取
    return n


def parse_all(force: bool = False) -> dict:
    paths = sorted(glob.glob(os.path.join(config.DATA_DIR, "**/*.pdf"), recursive=True))
    if not paths:
        return {"files": 0, "total": 0, "note": f"{config.DATA_DIR} 下沒有 PDF"}
    by_file: dict[str, int] = {}
    for path in paths:
        n = parse_file(path, force)
        by_file[os.path.basename(path)] = n
        log.info("解析完成 %s：%d 塊", os.path.basename(path), n)
    return {"files": len(paths), "total": sum(by_file.values()), "by_file": by_file}


# ──────────────────────── 階段二：快取 → embed → Qdrant ────────────────────────

def _load_cached_chunks() -> list[dict]:
    chunks: list[dict] = []
    for cache in sorted(glob.glob(os.path.join(config.CACHE_DIR, "*.chunks.jsonl"))):
        with open(cache) as f:
            for line in f:
                line = line.strip()
                if line:
                    chunks.append(json.loads(line))
    return chunks


def _qdrant_op(fn, *args, attempts: int = 6, **kwargs):
    """Qdrant 操作帶重試：偶發 'Server disconnected' 之類連線錯誤自動退避重試。"""
    for attempt in range(attempts):
        try:
            return fn(*args, **kwargs)
        except Exception as e:  # qdrant client 的連線錯誤型別多，統一攔截重試
            if attempt == attempts - 1:
                raise
            log.warning("Qdrant 第 %d 次重試：%s", attempt + 1, e)
            time.sleep(1.5 ** attempt)


def _ensure_collection(client: QdrantClient, dim: int, recreate: bool) -> None:
    existing = {c.name for c in _qdrant_op(client.get_collections).collections}
    if recreate and config.QDRANT_COLLECTION in existing:
        _qdrant_op(client.delete_collection, config.QDRANT_COLLECTION)
        existing.discard(config.QDRANT_COLLECTION)
    if config.QDRANT_COLLECTION not in existing:
        _qdrant_op(
            client.create_collection,
            collection_name=config.QDRANT_COLLECTION,
            vectors_config=qm.VectorParams(size=dim, distance=qm.Distance.COSINE),
        )


def embed_all(recreate: bool = False) -> dict:
    """讀快取 → 分批 embed → 寫 Qdrant。id 由 (來源,塊序號) 決定，重跑會覆蓋不重複。"""
    chunks = _load_cached_chunks()
    if not chunks:
        return {"embedded": 0, "note": "沒有快取，請先 parse"}

    client = QdrantClient(url=config.QDRANT_URL, timeout=60)
    ready = False
    total = 0
    for i in range(0, len(chunks), 64):
        batch = chunks[i : i + 64]
        vectors = nim_client.embed([c["text"] for c in batch], input_type="passage")
        if not ready:
            _ensure_collection(client, dim=len(vectors[0]), recreate=recreate)
            ready = True
        points = [
            qm.PointStruct(
                id=str(uuid.uuid5(_NS, f"{c['source']}:{c['idx']}")),
                vector=v,
                payload=c,
            )
            for v, c in zip(vectors, batch)
        ]
        _qdrant_op(
            client.upsert,
            collection_name=config.QDRANT_COLLECTION,
            points=points,
            wait=True,
        )
        total += len(batch)
        log.info("embed 進度：%d/%d", total, len(chunks))

    count = _qdrant_op(client.count, config.QDRANT_COLLECTION).count
    return {"embedded": total, "collection_count": count}


def ingest_all(force_parse: bool = False, recreate: bool = False) -> dict:
    """一鍵：先解析（用快取）再 embed。各階段現在獨立、可重試、不互相連累。"""
    return {"parse": parse_all(force_parse), "embed": embed_all(recreate)}
