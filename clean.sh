find . \( -path "*/.venv*" -o -path "*/litellm-proxy/litellm_postgres_data*" \) -prune -o -type d \( -name "__pycache__" -o -name ".pytest_cache" -o -name ".ruff_cache" \) -prune -exec rm -rf {} +
