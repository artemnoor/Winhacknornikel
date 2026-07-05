# ===== Научный клубок — Makefile =====
# Convenience targets for common dev tasks. Run from project root.

.PHONY: help install dev test test-fast test-verbose lint reset-data docker-up docker-down docker-logs

BACKEND_DIR := ./backend
FRONTEND_DIR := ./frontend

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2}'

install: ## Install backend + frontend deps
	cd $(BACKEND_DIR) && pip install -r requirements.txt
	@echo "Optional heavy deps (paddleocr): pip install -r $(BACKEND_DIR)/requirements-optional.txt"

dev: ## Start backend (uvicorn) on :8000
	cd $(BACKEND_DIR) && uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

dev-bg: ## Start backend in background
	cd $(BACKEND_DIR) && nohup uvicorn app.main:app --host 127.0.0.1 --port 8000 > /tmp/uvicorn.log 2>&1 &

test: ## Run pytest (verbose)
	cd $(BACKEND_DIR) && python -m pytest -v

test-fast: ## Run pytest (quiet)
	cd $(BACKEND_DIR) && python -m pytest -q

test-verbose: ## Run pytest with full output
	cd $(BACKEND_DIR) && python -m pytest -vv -s

lint: ## Run eslint on frontend
	cd $(FRONTEND_DIR) && bun run lint || true
	@# Also lint backend
	cd $(BACKEND_DIR) && python -m ruff check . || true

reset-data: ## Wipe all cached data (documents/storage/parser/ocr/slicer)
	rm -rf ./data /tmp/nornikel_modular_monolith
	@echo "Data cleared."

docker-up: ## Start via docker-compose
	docker-compose up --build

docker-down: ## Stop docker-compose
	docker-compose down

docker-logs: ## Tail docker-compose logs
	docker-compose logs -f

# ===== Frontend (Next.js) =====
.PHONY: fe-dev fe-lint fe-build
fe-dev: ## Start Next.js dev server on :3000
	cd $(FRONTEND_DIR) && bun run dev

fe-lint: ## Lint frontend
	cd $(FRONTEND_DIR) && bun run lint

# ===== Pipeline tester (live) =====
.PHONY: test-pipeline test-tony-keating
test-pipeline: dev-bg ## Run the Tony Keating PDF pipeline test (starts backend if needed)
	@sleep 3
	PYTHONPATH=$(BACKEND_DIR) python /home/z/my-project/scripts/test_pipeline_tony_keating.py
