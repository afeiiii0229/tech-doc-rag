#!/usr/bin/env bash
# 停止整套：OpenClaw gateway + RAG 容器。不會關閉 Docker Desktop 本身。
set -uo pipefail

PROJECT_DIR="/Users/afeiiii/Documents/Claude/Projects/tech_doc"
export PATH="$HOME/.npm-global/bin:$PATH"
DOCKER="$(command -v docker || echo /usr/local/bin/docker)"

log() { printf '\033[36m[stop]\033[0m %s\n' "$*"; }

# 1. OpenClaw gateway（綁在 18789 的 node）
PID="$(lsof -nP -iTCP:18789 -sTCP:LISTEN 2>/dev/null | grep node | awk '{print $2}' | head -1)"
if [ -n "${PID:-}" ]; then
  kill "$PID" 2>/dev/null && log "已停 OpenClaw gateway (pid $PID)"
else
  log "OpenClaw gateway 未在運行"
fi

# 2. RAG 容器
log "停止 rag-service + Qdrant…"
( cd "$PROJECT_DIR" && "$DOCKER" compose down )
log "完成。Docker Desktop 仍在運行（如需關閉請手動）。"
