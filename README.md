# Agora

Autonomous multi-agent platform that turns project documents into a Software Requirements Specification (SRS). Three LLM agents (Customer, Business Analyst and Domain Expert) hold a requirements meeting grounded in a knowledge graph, and the result is compiled into an IEEE, NASA or Agile SRS.

> **Local development only.** The API has no authentication, so do not expose it on a shared network.

## How it works

1. **Knowledge base:** upload documents, generate an ontology and build a Zep knowledge graph.
2. **Setup:** generate the agent personas and the meeting configuration.
3. **Meeting:** run the agents in a turn-based OASIS meeting, then normalize the transcript into requirements.
4. **Report:** compile the SRS, generate diagrams, export it, and refine it with a chat agent.

## Stack

| Part | Technology |
|---|---|
| Backend | Python 3.11, Flask, CAMEL OASIS |
| Frontend | Next.js, React, Vercel AI SDK |
| Knowledge graph | Zep Cloud |
| LLM | Any OpenAI-compatible API; the `litellm-proxy` submodule is optional |
| Storage | JSON and SQLite under `backend/uploads`; MongoDB for chat history |

## Prerequisites

- Python 3.11 and [uv](https://docs.astral.sh/uv/)
- Node.js 20.12 or newer
- A Zep Cloud API key and an OpenAI-compatible LLM endpoint
- MongoDB, only for chat history
- Docker, for MongoDB and the PlantUML and Draw.io servers

## Setup

```bash
git clone --recurse-submodules https://github.com/tamB2203579/sdlc-simulation-platform.git
```

```bash
npm run setup:all
```

Copy `.env.example` to `.env` at the repository root and fill in your values. Both the backend and the frontend read this file.

PDF export and Mermaid validation use Playwright Chromium. Install it after the frontend dependencies:

```bash
cd backend && uv run playwright install chromium
```

## Run

Start MongoDB, PlantUML (port 8080) and Draw.io (port 8081), so diagrams are drawn and edited on this machine:

```bash
docker compose up -d
```

```bash
npm run dev
```

The frontend runs on <http://localhost:3000> and the backend on <http://localhost:5000>.

## Checks

```bash
cd backend && uv run python -m pytest tests
```

```bash
cd frontend && npm run check
```

## License

AGPL-3.0
