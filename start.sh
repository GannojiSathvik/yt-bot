#!/usr/bin/env bash
# start.sh — Launch Creator Persona RAG stack (Ollama + FastAPI)
# Usage: ./start.sh
# Stop:  Ctrl+C  (all child processes killed automatically)

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# ── Colours ───────────────────────────────────────────────────────────────────
GREEN='\033[0;32m'; CYAN='\033[0;36m'; YELLOW='\033[1;33m'
RED='\033[0;31m'; BOLD='\033[1m'; RESET='\033[0m'
log() { echo -e "${BOLD}[$(date +%H:%M:%S)]${RESET} $*"; }
prefix_output() {
  local tag="$1" color="$2"
  while IFS= read -r line; do echo -e "${color}${BOLD}[${tag}]${RESET} ${line}"; done
}

# ── Load .env (robust parser — skips comments, strips quotes) ─────────────────
load_env() {
  local file="$1"
  while IFS= read -r line || [[ -n "$line" ]]; do
    # Skip blank lines and comment lines
    [[ -z "$line" || "$line" =~ ^[[:space:]]*# ]] && continue
    # Must contain = to be a valid assignment
    [[ "$line" != *=* ]] && continue
    local key="${line%%=*}"
    local val="${line#*=}"
    # Strip surrounding quotes (single or double)
    val="${val%\"}"
    val="${val#\"}"
    val="${val%\'}"
    val="${val#\'}"
    # Strip inline comments
    val="${val%%#*}"
    val="${val%"${val##*[! ]}"}"  # rtrim spaces
    # Export the variable
    export "$key=$val"
  done < "$file"
}

if [ -f ".env" ]; then
  log "${GREEN}Loading .env${RESET}"
  load_env ".env"
else
  log "${YELLOW}No .env found — copying from .env.example${RESET}"
  cp .env.example .env
  log "Edit .env with your YOUTUBE_API_KEY, then re-run ./start.sh"
  exit 1
fi

# ── Validate ──────────────────────────────────────────────────────────────────
API_KEY="${YOUTUBE_API_KEY:-}"
if [ -z "$API_KEY" ] || [ "$API_KEY" = "your_youtube_api_key_here" ]; then
  echo -e "${RED}❌  YOUTUBE_API_KEY is missing in .env${RESET}"
  echo "    Set it to your YouTube Data API v3 key and re-run."
  exit 1
fi

API_PORT="${API_PORT:-8000}"
OLLAMA_HOST="${OLLAMA_HOST:-http://localhost:11434}"
CHAT_MODEL="${CHAT_MODEL:-qwen2.5-32b-local:latest}"
EMBEDDING_MODEL="${EMBEDDING_MODEL:-nomic-embed-text:latest}"

# ── Kill children on Ctrl+C ───────────────────────────────────────────────────
PIDS=()
cleanup() {
  echo ""
  log "${YELLOW}Shutting down all services...${RESET}"
  for pid in "${PIDS[@]:-}"; do kill "$pid" 2>/dev/null || true; done
  wait 2>/dev/null || true
  log "${GREEN}All services stopped.${RESET}"
}
trap cleanup INT TERM EXIT

# ── 1. Start Ollama ───────────────────────────────────────────────────────────
log "${CYAN}Checking Ollama...${RESET}"
if curl -sf "${OLLAMA_HOST}/api/tags" >/dev/null 2>&1; then
  log "${GREEN}Ollama already running at ${OLLAMA_HOST} ✅${RESET}"
else
  if ! command -v ollama &>/dev/null; then
    echo -e "${RED}❌  ollama not found. Install from https://ollama.com${RESET}"
    exit 1
  fi
  log "Starting Ollama serve..."
  ollama serve 2>&1 | prefix_output "OLLAMA" "$CYAN" &
  PIDS+=($!)

  log "Waiting for Ollama to be ready (up to 15s)..."
  for i in $(seq 1 15); do
    sleep 1
    if curl -sf "${OLLAMA_HOST}/api/tags" >/dev/null 2>&1; then
      log "${GREEN}Ollama ready ✅${RESET}"
      break
    fi
    [ "$i" -eq 15 ] && log "${RED}Ollama did not respond — check logs above.${RESET}"
  done
fi

# ── 2. Ensure embedding model is present ─────────────────────────────────────
log "${YELLOW}Checking models...${RESET}"
if ollama list 2>/dev/null | grep -q "nomic-embed-text"; then
  log "${GREEN}nomic-embed-text found ✅${RESET}"
else
  log "Pulling ${EMBEDDING_MODEL}..."
  ollama pull "$EMBEDDING_MODEL" 2>&1 | prefix_output "PULL" "$YELLOW" || true
fi

# ── 3. Initialise SQLite DB ───────────────────────────────────────────────────
log "${CYAN}Initialising database...${RESET}"
python -c "
import sys; sys.path.insert(0, '.')
from backend.db.database import init_db
import config
init_db(config.DB_PATH)
print('DB ready:', config.DB_PATH)
" 2>&1 | prefix_output "DB" "$CYAN"

# ── 4. Kill stale process on API port ────────────────────────────────────────
if lsof -ti:"$API_PORT" >/dev/null 2>&1; then
  log "${YELLOW}Killing stale process on port ${API_PORT}${RESET}"
  lsof -ti:"$API_PORT" | xargs kill -9 2>/dev/null || true
  sleep 1
fi

# ── 5. Start FastAPI ──────────────────────────────────────────────────────────
log "${GREEN}Starting FastAPI on http://0.0.0.0:${API_PORT} ...${RESET}"
uvicorn backend.main:app \
  --host 0.0.0.0 \
  --port "$API_PORT" \
  --reload \
  --log-level info \
  2>&1 | prefix_output "API" "$GREEN" &
PIDS+=($!)

sleep 2

# ── Ready banner ──────────────────────────────────────────────────────────────
echo ""
echo -e "${BOLD}${GREEN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${RESET}"
echo -e "${BOLD}${GREEN}  Creator Persona RAG — Running${RESET}"
echo -e "${BOLD}${GREEN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${RESET}"
echo -e "  ${CYAN}API Docs ${RESET}: http://localhost:${API_PORT}/docs"
echo -e "  ${CYAN}Health   ${RESET}: http://localhost:${API_PORT}/health"
echo -e "  ${CYAN}Models   ${RESET}: http://localhost:${API_PORT}/v1/models"
echo -e "  ${CYAN}Ollama   ${RESET}: ${OLLAMA_HOST}"
echo -e "${BOLD}${GREEN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${RESET}"
echo ""
echo -e "  Press ${BOLD}Ctrl+C${RESET} to stop all services."
echo ""

wait
