# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 專案目標

技術手冊（NVIDIA NVOS / NVLink 交換器等）的 RAG + Agent 問答。隔離邊界刻意放在「碰資料」的層：
PDF 解析與向量庫關在 Docker 內；對話與生成由 host 上的 OpenClaw + NVIDIA NIM Nemotron 負責。
所有 LLM 能力（embedding / rerank / 生成）都走 **NVIDIA NIM 雲端 API**，本機不需要 GPU。

## 兩個執行體，分開部署

1. **rag-service + Qdrant —— 跑在 Docker**（本 repo 的 `docker-compose.yml`）。
   - `rag-service` 只做索引與檢索，**不做生成**。回傳帶 `source`/`page` 的片段。
   - Qdrant 不對 host 開埠；`rag-service` 只綁 `127.0.0.1:8000`。對外面只有本機進得來。
2. **OpenClaw —— 跑在 host**（npm 全域安裝，非容器；官方無 Docker image）。
   - 設定接 NIM Nemotron 當 LLM，並載入 `tech-doc-rag` Skill 去 `curl` rag-service。

> 改架構前先理解這個切分：**別把生成邏輯加進 rag-service**，那是 OpenClaw 端 agent 的職責；
> rag-service 的 `/answer` 只是「不靠 OpenClaw 也能端到端自測」的便利端點，不是正式問答路徑。

## 常用指令

```bash
# 一鍵啟動 / 停止整套（Docker 引擎 → RAG 容器 → 等健康 → OpenClaw gateway）
./start.sh                                # 依序拉起全部；可重複執行（已在跑的跳過）
./stop.sh                                 # 停 gateway + RAG 容器（不關 Docker Desktop）
# gateway 以 nohup 背景跑，log 在 .run/gateway.log；刻意不做開機自啟（要的話改 launchd）

# 起 / 重建容器
docker compose up -d --build
docker compose logs -f rag-service        # 看 RAG 服務日誌
docker compose down                       # 停

# 索引：兩階段，刻意拆開（解析慢但穩、embed 快但 NIM/Qdrant 會偶發斷線）
curl -X POST http://127.0.0.1:8000/parse              # 階段一：Docling 解析→切塊→存 cache/（已有快取則跳過）
curl -X POST "http://127.0.0.1:8000/parse?force=true" # 強制重新解析（換了切塊參數時）
curl -X POST "http://127.0.0.1:8000/embed?recreate=true"  # 階段二：讀快取→embed→寫 Qdrant（recreate 先清空）
curl -X POST http://127.0.0.1:8000/ingest             # 一鍵 parse+embed（兩階段已不互相連累）

# 檢索 / 端到端自測
curl -s http://127.0.0.1:8000/search -H 'Content-Type: application/json' \
     -d '{"query":"..."}' | jq .
curl -s http://127.0.0.1:8000/answer -H 'Content-Type: application/json' \
     -d '{"query":"..."}' | jq .

# 在容器內跑（例如改了解析邏輯想單獨驗）
docker compose exec rag-service python -c "from app import ingest; print(ingest.ingest_all())"
```

OpenClaw（host，需 Node 24；npm 全域 prefix 已改 ~/.npm-global，免 sudo）：
```bash
npm install -g openclaw@latest
# 設定（非互動）：用 config patch 合併 provider，注入 .env 的 NIM key（勿硬寫進 repo）
openclaw config patch --file <(sed "s|nvapi-REPLACE_ME|$NIM_API_KEY|" openclaw/openclaw.json)
openclaw config set gateway.mode local
openclaw config set gateway.auth.mode none          # 只綁 loopback，本機單機開發免 token
openclaw config set tools.deny '["web_search","web_fetch"]' --strict-json  # 見下方 gotcha
cp -r openclaw/skills/tech-doc-rag ~/.openclaw/skills/
openclaw gateway --bind loopback &                  # 起 gateway（dashboard: http://127.0.0.1:18789）
openclaw agent --agent main -m "<NVOS 問題>"        # 非互動測一輪 agent
```

**OpenClaw gotchas（踩過的坑）**：
- **agent 會優先抓 `web_search`**：對資訊查詢型問題，模型預設想上網，導致不用我們的 RAG Skill
  （且 web_search 無 provider 會報錯）。**必須 `tools.deny` 擋掉 web 工具**，並把 Skill 描述寫成
  「這類問題唯一來源、別上網別靠記憶」，agent 才會穩定走 RAG。見 `openclaw/skills/tech-doc-rag/SKILL.md`。
- **改 config 或 skill 後要重啟 gateway** 才生效（`openclaw config set` 會提示 "Restart the gateway"）。
- **gateway 不是用 `openclaw gateway stop` 一定停得掉**：它可能是手動起的前景/背景 node 程序，
  必要時 `lsof -nP -iTCP:18789 -sTCP:LISTEN` 找 pid 直接 kill，再 `--force` 重啟。
- 要長期常駐用 `openclaw onboard --install-daemon`（裝成 launchd 服務）。
- 驗證 Skill 是否被認得：`openclaw skills check` / `openclaw skills info tech-doc-rag`。

## rag-service 程式結構（`rag-service/app/`）

- `config.py` — 全部設定從環境變數讀，集中在這裡。
- `nim_client.py` — NIM 三個端點：`embed`(注意 `input_type` 建索引用 `passage`、查詢用 `query`，
  兩者向量不同)、`rerank`(走非 OpenAI 標準的 `/ranking`)、`chat`。用 httpx 直打不是 openai SDK，
  就是為了塞 `input_type` 和打 `/ranking`。
- `ingest.py` — **兩階段**：
  - `parse_all` / `parse_file`：Docling(OCR 關閉、TableFormer 開) → HybridChunker 結構切塊
    (max_tokens=480，實測全塊 ≤510，安全壓在 embedqa 512 以下) → 存 `/cache/<檔>.chunks.jsonl`
    (原子寫入)。已有快取則跳過，省下整份重新解析(NVOS 約 25 分鐘)。
  - `embed_all`：讀快取 → NIM 向量化 → Qdrant。**point id 用 `uuid5(來源:塊序號)` → 冪等**，
    重跑 embed 會覆蓋而非重複。collection 維度在第一批動態建立。
  - Qdrant 操作包 `_qdrant_op` 重試（偶發 "Server disconnected"）。
- `retrieval.py` — 向量召回 `SEARCH_TOP_K` 筆 →(可選)NIM rerank→ 取 `RERANK_TOP_K` 筆。
  **rerank 端點不通會自動降級**用向量分數，不讓整條掛掉（`RERANK_ENABLED=false` 可直接關）。
- `main.py` — FastAPI：`/health` `/parse` `/embed` `/ingest` `/search` `/answer`。

## 改動時要注意的點

- **PDF 解析是這專案的真正難點**，不是模型。曾用 `pymupdf4llm` 當基線，實測 NVOS 三欄表會欄位錯亂、
  截斷，故已改用 **Docling**（OCR 關閉，因 PDF 是數位文字檔；TableFormer 開）。表格保真度大幅提升。
  再要升級（讀圖表數據、海量文件）才換 NVIDIA `nv-ingest`——**只需替換 `parse_file` 的 Docling 段**，
  快取 jsonl 的 schema 與 `embed_all` 介面別動。
- **NIM 雲端端點會偶發失敗**：embeddings 實測約 1/4 機率回 5xx（非速率限制，壓測無 429）。
  `nim_client._post` 對 5xx 與 429 都退避重試；別把重試拿掉。
- **模型 ID 不要寫死在程式**，全部走 `.env`（`NIM_CHAT_MODEL` / `NIM_EMBED_MODEL` / `NIM_RERANK_MODEL`）。
  `.env.example` 裡的值是常見預設，實際 ID 以 build.nvidia.com 為準，可能需更新。
- **`.env` 與 `rag-service/data/` 不進 git**（見 `.gitignore`）。即使是公開文件，PDF 也別入庫。
- compose 內 `rag-service` 以服務名 `qdrant` 連向量庫；`docker-compose.yml` 用 environment 覆蓋
  `.env` 裡對外用的 `QDRANT_URL`，兩處別搞混。
- 改 `NIM_CHAT_MODEL` 時，OpenClaw 那邊 `openclaw.json` 的 `models.providers.nim.models[].id`
  和 `agents.defaults.model.primary` 要一起改，兩邊得對上。
