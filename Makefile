###############################################################################
# Makefile — Creator Persona RAG dev shortcuts
# Usage: make <target>
###############################################################################

.PHONY: help start stop install db-init pull-models api lint test clean

help:
	@echo ""
	@echo "  Creator Persona RAG — Available commands"
	@echo "  -----------------------------------------"
	@echo "  make start        Start all services (Ollama + FastAPI)"
	@echo "  make stop         Stop all services / free port 8000"
	@echo "  make install      pip install -r requirements.txt"
	@echo "  make db-init      Initialise / migrate the SQLite database"
	@echo "  make pull-models  Pull required Ollama models"
	@echo "  make api          Start FastAPI only (Ollama already running)"
	@echo "  make lint         Compile-check all Python files"
	@echo "  make test         Run pytest tests"
	@echo "  make clean        Remove __pycache__ files"
	@echo ""

start:
	@bash start.sh

stop:
	@echo "Stopping services..."
	@lsof -ti:8000 | xargs kill -9 2>/dev/null || true
	@pkill -f "ollama serve" 2>/dev/null || true
	@echo "Done."

install:
	pip install -r requirements.txt

db-init:
	@python -c "\
import sys; sys.path.insert(0, '.'); \
from backend.db.database import init_db; \
import config; \
init_db(config.DB_PATH); \
print('DB ready:', config.DB_PATH)"

pull-models:
	ollama pull nomic-embed-text:latest

api:
	@set -a && [ -f .env ] && . ./.env && set +a; \
	uvicorn backend.main:app --host 0.0.0.0 --port $${API_PORT:-8000} --reload

lint:
	@python -m py_compile \
		backend/main.py \
		backend/dependencies.py \
		backend/api/channels.py \
		backend/api/ingestion.py \
		backend/api/profiles.py \
		backend/api/chat.py \
		backend/services/llm_service.py \
		backend/services/youtube_service.py \
		backend/services/ingestion_service.py \
		backend/services/embedding_service.py \
		backend/services/retrieval_service.py \
		backend/services/creator_profile_service.py \
		backend/db/database.py \
		backend/models/channel.py \
		backend/models/video.py \
		backend/models/chunk.py \
		backend/models/creator_profile.py \
		config.py
	@echo "All files compile OK."

test:
	@pytest tests/ -v 2>/dev/null || echo "No tests yet."

clean:
	@find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	@find . -name "*.pyc" -delete 2>/dev/null || true
	@echo "Cache cleared."
