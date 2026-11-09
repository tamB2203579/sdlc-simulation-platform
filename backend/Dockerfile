FROM node:26-bookworm-slim AS dependencies
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json frontend/.npmrc ./
RUN npm ci

FROM ghcr.io/astral-sh/uv:0.13.7 AS uv

FROM python:3.11-slim-bookworm AS runtime
WORKDIR /app/backend
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never \
    PLAYWRIGHT_BROWSERS_PATH=/opt/playwright \
    FLASK_DEBUG=false \
    PATH="/app/backend/.venv/bin:${PATH}"

COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    uv export --locked --offline --no-cache --no-dev --no-emit-project --no-hashes > /tmp/constraints.txt \
    && uv venv --no-cache \
    && uv pip install --no-cache --torch-backend=cpu -r pyproject.toml -c /tmp/constraints.txt \
    && python -c "from importlib.metadata import version; assert version('torch').endswith('+cpu')" \
    && rm /tmp/constraints.txt
RUN playwright install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --user-group app \
    && install -d -o app -g app uploads logs

COPY --from=dependencies /app/frontend/node_modules/mermaid/dist/mermaid.min.js /app/frontend/node_modules/mermaid/dist/
COPY backend/app/ ./app/
COPY backend/scripts/ ./scripts/
COPY backend/run.py ./

USER app
EXPOSE 5000
CMD ["python", "run.py"]
