FROM python:3.11-slim

# Docling 版面分析/影像處理需要的系統庫
RUN apt-get update && apt-get install -y --no-install-recommends \
        libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 預載模型，讓執行時完全不需連外下載（符合隔離/離線）：
#  - Docling 版面 + TableFormer 表格結構模型
#  - HybridChunker 預設用的 tokenizer
RUN python -c "from docling.utils.model_downloader import download_models; download_models()" && \
    python -c "from transformers import AutoTokenizer; AutoTokenizer.from_pretrained('sentence-transformers/all-MiniLM-L6-v2')"

COPY app ./app

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
