# Agora

Multi-agent platform that turns project documents into a Software Requirements Specification (SRS). LLM agents playing the stakeholder roles hold a requirements meeting grounded in a knowledge graph; the result is normalized into requirements and written up as an IEEE, NASA or Agile SRS.

## How it works

1. **Knowledge base:** upload PDF, DOCX, Markdown or text files, generate an ontology and build a Zep knowledge graph.
2. **Setup:** generate the agent personas and the meeting configuration.
3. **Meeting:** the agents run a protocol-driven OASIS meeting that stops once it converges; the transcript is normalized into requirements.
4. **Report:** a ReACT agent writes each SRS chapter from the requirements, the transcript and the graph. Add UML and ER diagrams, edit with the report agent, and export Markdown, DOCX, PDF, ZIP or draw.io.
5. **Review:** review each requirement, ask the stakeholders in a chat grounded in the transcript, and sign off a baseline.

## Stack

| Part | Technology |
|---|---|
| Backend | Python 3.11, Flask (waitress outside debug), CAMEL OASIS |
| Frontend | Next.js, React, Vercel AI SDK |
| Knowledge graph | Zep Cloud |
| LLM | An OpenAI-compatible API, called directly or through the LiteLLM proxy in `litellm-proxy` |
| Storage | JSON and SQLite under `backend/uploads`; MongoDB for chat history |
| Diagrams | PlantUML and draw.io servers (Docker) |

## Setup

Requires Python 3.11 with [uv](https://docs.astral.sh/uv/), Node.js 20.12+, Docker, a Zep Cloud API key and an LLM endpoint.

### 1. Install

```bash
git clone --recurse-submodules https://github.com/tamB2203579/sdlc-simulation-platform.git
cd sdlc-simulation-platform
npm run setup:all
cd backend && uv run playwright install chromium
```

Chromium is used for PDF export and diagram validation.

### 2. Configure

```bash
cp .env.example .env
```

Fill in `ZEP_API_KEY`, the MongoDB credentials and the LLM variables below. The backend, the frontend and Docker Compose all read this one file.

### 3. Connect an LLM

The app needs a chat model and an embedding model behind an OpenAI-compatible API, reached either directly or through the bundled LiteLLM proxy.

| Variable | Provider directly | LiteLLM proxy |
|---|---|---|
| `LLM_BASE_URL` | e.g. `https://api.openai.com/v1` | `http://localhost:8092/v1` |
| `COMPOSE_LLM_BASE_URL` | Same URL as seen from Docker | `http://host.docker.internal:8092/v1` |
| `LLM_API_KEY` | Provider key | `LITELLM_MASTER_KEY` or a virtual key |
| `LLM_MODEL_NAME`, `LLM_EMBEDDING_MODEL` | Provider model names | Model names added in LiteLLM |

To use the LiteLLM proxy (Postgres, Redis and one key for several providers):

```bash
cd litellm-proxy
cp .env.example .env   # set LITELLM_MASTER_KEY, DB_USERNAME, DB_PASSWORD
docker compose up -d   # add --profile embedding for a local TEI embedding server (NVIDIA GPU)
```

Then add the chat and embedding models at <http://localhost:8092/ui>, signing in with `DB_USERNAME` and `DB_PASSWORD`.

## Run

### Local

```bash
docker compose up -d mongodb plantuml drawio
npm run dev
```

The frontend runs on <http://localhost:3000> and the backend on <http://localhost:5000>. The backend reloads on code changes only with `FLASK_DEBUG=true`.

### Docker

```bash
docker compose up -d --build
```

The frontend runs on <http://localhost:3000>; the backend stays inside the Docker network.

For production, `docker-compose.prod.yml` runs the built images behind a Cloudflare tunnel and needs `TUNNEL_TOKEN` in `.env`:

```bash
docker compose -f docker-compose.prod.yml up -d
```

## License

AGPL-3.0
