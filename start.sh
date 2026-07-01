#!/usr/bin/env bash
# 依序啟動整套：Docker 引擎 → rag-service + Qdrant（等健康）→ OpenClaw gateway。
# 每一步都等前一步就緒才繼續。可重複執行（已在跑的會跳過）。
set -euo pipefail

PROJECT_DIR="/Users/afeiiii/Documents/Claude/Projects/tech_doc"
export PATH="$HOME/.npm-global/bin:$PATH"
DOCKER="$(command -v docker || echo /usr/local/bin/docker)"
RUN_DIR="$PROJECT_DIR/.run"
GW_LOG="$RUN_DIR/gateway.log"
mkdir -p "$RUN_DIR"

log() { printf '\033[36m[start]\033[0m %s\n' "$*"; }
die() { printf '\033[31m[start] %s\033[0m\n' "$*" >&2; exit 1; }

# ── 1. Docker 引擎 ──────────────────────────────────────────────
if ! "$DOCKER" info >/dev/null 2>&1; then
  log "Docker 引擎未啟動，開啟 Docker Desktop…"
  open -a Docker
  log "等待引擎就緒（最多 120 秒）…"
  for _ in $(seq 1 60); do
    if "$DOCKER" info >/dev/null 2>&1; then break; fi
    sleep 2
  done
  "$DOCKER" info >/dev/null 2>&1 || die "Docker 引擎 120 秒內未就緒，中止。"
fi
log "Docker 引擎 OK"

# ── 2. RAG stack（rag-service + Qdrant）────────────────────────
log "啟動 rag-service + Qdrant…"
( cd "$PROJECT_DIR" && "$DOCKER" compose up -d )

log "等待 rag-service 健康（最多 60 秒）…"
for _ in $(seq 1 30); do
  if curl -sf http://127.0.0.1:8000/health >/dev/null 2>&1; then break; fi
  sleep 2
done
curl -sf http://127.0.0.1:8000/health >/dev/null 2>&1 || die "rag-service 未在 60 秒內健康，看 docker compose logs。"
log "rag-service OK"

# ── 3. OpenClaw gateway ────────────────────────────────────────
if lsof -nP -iTCP:18789 -sTCP:LISTEN 2>/dev/null | grep -q node; then
  log "OpenClaw gateway 已在運行（127.0.0.1:18789），跳過"
else
  log "啟動 OpenClaw gateway…"
  # nohup + 背景：腳本結束/關掉終端機後 gateway 仍續跑
  nohup openclaw gateway --bind loopback >"$GW_LOG" 2>&1 &
  for _ in $(seq 1 20); do
    if grep -q "ready" "$GW_LOG" 2>/dev/null; then break; fi
    sleep 1
  done
  if grep -q "ready" "$GW_LOG" 2>/dev/null; then
    log "gateway ready"
  else
    log "gateway 啟動中（若卡住看 $GW_LOG）"
  fi
fi

echo
log "全部就緒："
echo "  Dashboard  : http://127.0.0.1:18789"
echo "  RAG API    : http://127.0.0.1:8000/health"
echo "  Gateway log: $GW_LOG"
echo "  停止整套   : ./stop.sh"
