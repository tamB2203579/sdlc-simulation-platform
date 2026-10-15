# Agora — developer task runner.
# Usage: `make <target>` (run `make help` to list targets).
# On Windows, install `make` (e.g. `choco install make`) or use the npm
# scripts directly (e.g. `npm run dev`); each target maps to one below.

.DEFAULT_GOAL := help
.PHONY: help setup setup-backend setup-frontend submodules dev backend \
        frontend build lint test test-backend clean proxy-up proxy-down

help: ## Show this help
	@echo "Agora — available targets:"
	@grep -E '^[a-zA-Z0-9_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

setup: ## Install all dependencies (root + frontend + backend)
	npm run setup:all

setup-frontend: ## Install frontend dependencies
	npm run setup

setup-backend: ## Sync the backend Python environment (uv)
	npm run setup:backend

submodules: ## Fetch/init git submodules (e.g. litellm-proxy)
	git submodule update --init --recursive

dev: ## Run backend + frontend together
	npm run dev

backend: ## Run the Flask backend only (http://localhost:5000)
	npm run backend

frontend: ## Run the Next.js frontend only (http://localhost:3000)
	npm run frontend

build: ## Build the frontend for production
	npm run build

lint: ## Lint the frontend
	cd frontend && npm run lint

test: test-backend ## Run all tests

test-backend: ## Run backend tests (pytest)
	cd backend && uv run pytest

proxy-up: ## Start the LiteLLM proxy (Docker)
	cd litellm-proxy && docker compose up -d

proxy-down: ## Stop the LiteLLM proxy (Docker)
	cd litellm-proxy && docker compose down

clean: ## Remove build artifacts and caches
	rm -rf frontend/.next
	rm -rf backend/**/__pycache__ backend/.pytest_cache
