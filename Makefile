.PHONY: help start install dev pull-models lint format test check clean

help:
	@echo "make install      Install runtime dependencies"
	@echo "make dev          Install runtime dependencies and Ruff"
	@echo "make start        Launch the Streamlit ingestion UI"
	@echo "make pull-models  Pull the configured Ollama embedding model"
	@echo "make format       Sort imports and format Python files"
	@echo "make check        Check lint, formatting and offline tests"
	@echo "make clean        Remove project bytecode caches"

start:
	python3 -m streamlit run app.py

install:
	python3 -m pip install -r requirements.txt

dev: install
	python3 -m pip install ruff==0.13.1

pull-models:
	ollama pull "$$(python3 -c 'from config import EMBEDDING_MODEL; print(EMBEDDING_MODEL)')"

format:
	ruff check --select I --fix .
	ruff format .

lint:
	ruff check .
	ruff format --check .

test:
	python3 -B -m unittest discover -s tests

check: lint test

clean:
	@rm -rf __pycache__ tests/__pycache__
