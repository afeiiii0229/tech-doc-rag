# tech_doc — 技術文件 RAG + Agent

對 NVIDIA NVOS（NVLink 交換器）等技術手冊做檢索問答。
RAG 檢索與向量庫關在 Docker 內隔離；對話由 host 上的 **OpenClaw** + **NVIDIA NIM Nemotron** 負責。

## 架構

```
使用者 ──> OpenClaw (host, Node daemon)
              │  Skill: tech-doc-rag
              │  curl 127.0.0.1:8000/search
              ▼
        ┌─────────────── Docker (隔離) ───────────────┐
        │  rag-service (FastAPI)  ──>  Qdrant (向量庫) │
        └──────────────────────────────────────────────┘
              │ embedding / rerank / 生成
              ▼
        NVIDIA NIM (雲端 API)
```

- **生成**在 OpenClaw 端的 Nemotron；**rag-service 只負責索引+檢索**，回傳帶 `source`/`page` 的原文片段。
- `/answer` 端點可不靠 OpenClaw 端到端自測。

## 快速開始

1. 申請 NIM API key（https://build.nvidia.com），複製設定：
   ```bash
   cp .env.example .env      # 填入 NIM_API_KEY，確認模型 ID
   ```
2. 把 PDF 放進 `rag-service/data/`。
3. 起容器並建索引：
   ```bash
   docker compose up -d --build
   curl -X POST http://127.0.0.1:8000/ingest
   ```
4. 自測檢索 / 問答：
   ```bash
   curl -s http://127.0.0.1:8000/search -H 'Content-Type: application/json' \
        -d '{"query":"how to configure NVLink"}' | jq .
   curl -s http://127.0.0.1:8000/answer -H 'Content-Type: application/json' \
        -d '{"query":"how to configure NVLink"}' | jq .
   ```
5. 接 OpenClaw（host）：見 `openclaw/` 內的 `openclaw.json` 與 Skill，安裝步驟見 CLAUDE.md。

## 日常啟動 / 停止

OpenClaw 與 RAG stack 都裝好後，用腳本一鍵照順序拉起整套（Docker 引擎 → RAG 容器 → 等健康 → OpenClaw gateway）：

```bash
./start.sh     # 依序啟動全部，可重複執行（已在跑的會跳過）；結束印出 dashboard / API 網址
./stop.sh      # 停 gateway + RAG 容器（不關 Docker Desktop）
```

gateway 以 nohup 背景執行，關掉終端機仍續跑；log 在 `.run/gateway.log`。
（刻意不做開機自動啟動；要的話可改裝成 launchd。）
