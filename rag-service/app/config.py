import os


def _int(name: str, default: int) -> int:
    return int(os.getenv(name, default))


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).lower() in ("1", "true", "yes")


# NIM
NIM_API_KEY = os.getenv("NIM_API_KEY", "")
NIM_BASE_URL = os.getenv("NIM_BASE_URL", "https://integrate.api.nvidia.com/v1").rstrip("/")
NIM_CHAT_MODEL = os.getenv("NIM_CHAT_MODEL", "nvidia/llama-3.3-nemotron-super-49b-v1")
NIM_EMBED_MODEL = os.getenv("NIM_EMBED_MODEL", "nvidia/nv-embedqa-e5-v5")
NIM_RERANK_MODEL = os.getenv("NIM_RERANK_MODEL", "nvidia/llama-3.2-nv-rerankqa-1b-v2")

# Qdrant
QDRANT_URL = os.getenv("QDRANT_URL", "http://qdrant:6333")
QDRANT_COLLECTION = os.getenv("QDRANT_COLLECTION", "tech_docs")

# RAG 行為
CHUNK_TOKENS = _int("CHUNK_TOKENS", 800)
CHUNK_OVERLAP = _int("CHUNK_OVERLAP", 120)
SEARCH_TOP_K = _int("SEARCH_TOP_K", 20)
RERANK_TOP_K = _int("RERANK_TOP_K", 6)
RERANK_ENABLED = _bool("RERANK_ENABLED", True)

# 來源 PDF 掛載點（docker-compose 掛 ./rag-service/data -> /data，唯讀）
DATA_DIR = os.getenv("DATA_DIR", "/data")

# 解析結果快取（可寫，掛 ./rag-service/cache -> /cache）。解析慢，落地後 embed 可獨立重跑。
CACHE_DIR = os.getenv("CACHE_DIR", "/cache")
