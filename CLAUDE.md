# CLAUDE.md — Implementation Plan (TS-03 → TS-06)

> Working guidance for Claude Code sessions on this repository.
> **Scope of this plan:** the Input Ingestion slice of the platform — frontend scaffolding
> (TS-03), the intake/home screen + upload-to-project wiring (TS-04), multi-format document
> readers (TS-05), and text cleaning + semantic chunking (TS-06).
> **STATUS: plan approved (2026-10-16). TS-03 ✅ TS-04 ✅ TS-05 ✅ TS-06 ✅ complete (committed).**
> Decisions locked: PyMuPDF (PDF) + python-docx (docx); brand = Agora; commits carry no
> Claude attribution (per user, 2026-10-16).

---

## 1. Project context

**Agora** (a.k.a. DevOASIS in the reference folder tree) is an autonomous multi-agent
simulation platform that automates the **software requirements engineering** phase of the SDLC.
It ingests an unstructured project brief, simulates stakeholder agents (Customer, Business
Analyst, Domain Expert) that negotiate over a shared environment, keeps long-term memory in a
Temporal Knowledge Graph, and produces an IEEE-830 SRS with human-in-the-loop review.

- Source docs: `thesis-proposal.pdf`, `srs-ieee.pdf` (both read).
- This plan covers **only Module 1.0 "Input Ingestion"** of the 6-module decomposition:
  ingest → preprocess/chunk → (later) seed knowledge graph.

### Target tech stack (from SRS §2.5)
- **Backend:** Python 3.11, Flask 3 + Flask-CORS, `uv` for deps, SQLite, PyMuPDF, LiteLLM
  gateway, Redis, Zep Cloud / Graphiti. (OASIS + CAMEL-AI for later simulation modules.)
- **Frontend:** Next.js + TypeScript, TailwindCSS, **shadcn/ui**, D3.js for graph viz.

---

## 2. Current repository state (verified 2026-10-16)

```
sdlc-simulation-platform/
├── package.json          # root: concurrently runs backend+frontend; "backend" = `uv run python run.py`
├── .env.example          # LLM_API_KEY / LLM_BASE_URL / LLM_MODEL_NAME / ZEP_API_KEY
├── litellm-proxy/        # git submodule
├── backend/
│   ├── pyproject.toml     # uv project, py3.11; deps incl. PyMuPDF, charset-normalizer, chardet
│   ├── requirements.txt   # mirror of deps (no python-docx / docling)
│   ├── main.py            # EMPTY  ← npm expects run.py, which is missing
│   └── app/
│       ├── __init__.py    # EMPTY  ← no Flask app factory yet
│       ├── config.py      # ✅ upload + chunk + simulation settings ready
│       ├── api/           # empty (no blueprints)
│       ├── core/          # empty (no db / redis / gateway)
│       ├── models/        # empty (no ORM / dataclasses)
│       ├── services/      # ontology_generator.py ✅
│       └── utils/         # llm_client, logger (UTF-8), zep_client, ontology ✅
└── frontend/              # ❌ does not exist yet
```

**Conventions to follow** (observed in existing code):
- Module docstrings; Google-style docstrings; full type hints.
- Logging via `app.utils.logger` (`get_logger(__name__)`), never bare `print`.
- Small, single-responsibility classes; pure helper functions prefixed `_`.
- Windows-aware: UTF-8 stdout handling already exists in `logger.py`.

**Commands:**
- Backend dev: `npm run backend` → `cd backend && uv run python run.py`
- Frontend dev: `npm run frontend` → `cd frontend && npm run dev`
- Both: `npm run dev` (concurrently)
- Backend tests: `cd backend && uv run pytest`

---

## 3. Open decisions (need your confirmation before/while coding)

1. **`run.py` vs `main.py`:** npm's `backend` script calls `run.py`, but only an empty
   `main.py` exists. **Plan: create `backend/run.py` as the Flask entrypoint** and leave/remove
   `main.py`. Confirm OK.
2. **`.docx` reader dependency:** neither `python-docx` nor `docling` is installed. The SRS
   names `python-docx`; the task note allows Docling **or** PyMuPDF. Docling is a large/heavy
   dependency. **Recommendation: add `python-docx`** for `.docx` (lightweight, matches SRS) and
   keep **PyMuPDF** for PDF. Confirm, or say if you want Docling.
3. **Project naming:** package.json says `Agora`; the reference tree says `DevOASIS`. I'll use
   **Agora** in code/metadata unless you prefer otherwise.
4. **TS-04 ↔ TS-08 coupling:** TS-04 (home UI) needs the `POST /projects` upload+create API and
   the `GET .../graph` nodes/edges API, which are TS-08 deliverables. **Plan: build the minimal
   TS-08 API surface needed to unblock TS-04** (project create from upload + a graph endpoint
   returning seeded/empty nodes & edges), wired to SQLite. Full simulation endpoints stay out of
   scope here.
5. **UI mockups:** For TS-04 you will send **2 reference screenshots**. I will **not** build the
   home UI until those arrive — scaffolding (TS-03) and the API/parsing backend (TS-05/06) do not
   depend on them and can proceed first.
6. **Reference repo:** TS-05/06 should mirror parser/chunking/UTF-8/cleaning patterns from
   `https://github.com/tamB2203579/CatRAG`. I will fetch & analyze it at the start of TS-05
   (post-approval), then adapt into our structure with PyMuPDF/python-docx.

---

## 4. Roadmap

### TS-03 — Frontend infrastructure  ✅ DONE (2026-10-16)
**Goal:** reusable Next.js + TS + Tailwind + shadcn/ui skeleton, DRY, no duplication.

**As-built notes (read before touching the frontend):**
- Stack: Next.js **15.5.28** (App Router, Turbopack), React **19.1**, Tailwind **v4**,
  shadcn **v4 "Nova"** (`style: base-nova`, components built on **@base-ui/react**, `cn` from the
  `cn` package — *not* classic Radix shadcn). `npx shadcn@latest add <name>` works.
- **Central styling file: `frontend/src/styles/theme.css`** — the ONE place to edit brand
  colors, fonts, and radius. `globals.css` only imports it + maps the vars into Tailwind via
  `@theme inline`. Fonts load in `layout.tsx` (next/font) and bind to `--font-sans`/`--font-mono`;
  fallback stacks live in `theme.css`. Dark mode via `next-themes` (class strategy).
- Foundations in place: `lib/constants.ts` (allowed exts, 50 MB cap, API base — single source,
  mirrors backend), `lib/types.ts`, `lib/file-validation.ts`, `api/client.ts` (ApiError + fetch
  wrapper), `api/projects.ts` (create/get/graph, written against the TS-04/08 contract),
  `stores/project-store.ts` (Zustand), `components/common/{theme-provider,page-shell}.tsx`.
- Folder skeleton created: `components/{common,graph,step1..5,history}`, `api/`, `stores/`,
  `lib/`, `assets/`. `next.config.ts` pins `turbopack.root` to silence the monorepo-lockfile warning.
- Verified: `tsc --noEmit` ✅, `eslint` ✅, `next build` ✅ (`/` prerenders).

Steps:
1. `create-next-app` in `frontend/` (TypeScript, App Router, Tailwind, ESLint, `src/` dir,
   import alias `@/*`).
2. Init **shadcn/ui**; add base primitives actually needed (button, input, card, textarea,
   dialog, toast/sonner, progress). Avoid pulling unused components.
3. Establish the folder structure (frontend only — backend layout already exists):
   ```
   frontend/src/
   ├── app/            # routes: / (home), later /project/[id]/step-1..5
   ├── components/
   │   ├── common/     # shared: Dropzone, FileChip, PageShell, etc.
   │   ├── graph/      # D3 graph wrapper (stub now)
   │   └── step1..5/   # per-step UI (step1 = intake, built in TS-04)
   ├── api/            # typed REST client (fetch wrapper + endpoints)
   ├── stores/         # global state (Zustand) — project/session
   ├── lib/            # utils (cn, formatters, constants)
   └── assets/         # css, icons, logos
   ```
4. Cross-cutting setup: typed `apiClient` (base URL from `NEXT_PUBLIC_API_BASE_URL`), a
   `Zustand` store scaffold, shared constants (`ALLOWED_EXTENSIONS`, `MAX_FILE_SIZE = 50MB`),
   theme tokens, `cn()` helper.
5. Env: `frontend/.env.local.example` with `NEXT_PUBLIC_API_BASE_URL`.

**DRY/anti-code-smell guardrails:** single source for allowed extensions & size cap; one API
error-handling path; presentational components separated from data/store logic; no magic numbers.

**Acceptance:** `npm run frontend` serves a blank themed home shell; `npm run dev` runs both.

---

### TS-04 — Intake / Home screen  ✅ DONE (2026-10-16)

**As-built notes:**
- Backend TS-08 surface: `run.py` entrypoint + `app/__init__.py` factory (CORS, JSON error
  handlers, `/api/health`), `core/database.py` (SQLite at `backend/data/agora.db`),
  `models/project_model.py` (Project dataclass), `api/project_routes.py`
  (`POST /api/projects`, `GET /api/projects/<id>`), `api/graph_routes.py`
  (`GET /api/projects/<id>/graph` → empty graph). Uploads saved to `uploads/<project_id>/`.
  Integration tests in `tests/test_project_routes.py` (7 passing).
- Frontend: home screen matching the mockups — `SiteHeader`, hero (`HeroSection`) sized to fill
  the viewport with a faint `ScrollHint`, `WorkflowPanel` (data in `lib/workflow-steps.ts`),
  `SpecificationInput` (brief textarea + dropzone + submit → createProject → `/project/[id]`).
  Reusable `FileDropzone` (empty + compact variants) and `AttachedFileRow` (single red lucide
  FileText icon for every file). Brand palette + fonts (Plus Jakarta Sans / Geist / JetBrains
  Mono) applied via `styles/theme.css`. Logo at `public/agora-logo.jpg`.
- Verified: `tsc` ✅, `next build` ✅, backend endpoints exercised via curl ✅, pytest ✅.

**Original plan (for reference):**
**Goal:** home page that accepts a text brief + drag-and-drop docs (`.txt/.md/.pdf/.docx`,
≤50MB), posts to the backend, creates a project, and routes forward with the returned
`project_id`.

Backend (minimal TS-08 surface to unblock):
1. Flask app factory in `app/__init__.py` + `backend/run.py` entrypoint; register CORS, config,
   error handlers, blueprints; ensure `UPLOAD_FOLDER` exists.
2. `core/database.py`: SQLite connection/init (projects, tasks tables).
3. `models/project_model.py`: Project dataclass + persistence helpers.
4. `api/project_routes.py`:
   - `POST /api/projects` — multipart (description text + optional files). Validates extension
     whitelist + 50MB cap, saves to `uploads/`, creates project row, returns `{project_id, ...}`.
   - `GET /api/projects/<id>` — project status/metadata.
5. `api/graph_routes.py`:
   - `GET /api/projects/<id>/graph` — returns `{nodes: [], edges: []}` (empty/seed for now;
     real data arrives when the ingestion→ontology pipeline lands).

Frontend:
6. Dropzone + textarea intake component (`components/step1/`), reusing `common/Dropzone` &
   `FileChip` from TS-03; client-side validation mirroring backend rules.
7. Wire to `api/` client; show upload progress + error toasts; on success store `project_id` and
   navigate.

**Acceptance:** user drops a valid file + types a brief → project row created, files on disk,
`project_id` returned and persisted in the store; invalid type/oversize rejected both sides.

---

### TS-05 — Multi-format document readers  ✅ DONE (2026-10-16)
**As-built:** `services/document_parser/` package — `base.py` (`ParsedDocument`, `BaseReader`),
`pdf_reader.py` (PyMuPDF / `import pymupdf`; handles encrypted + scanned-image PDFs),
`docx_reader.py` (python-docx; paragraphs + tables), `text_reader.py` (txt/md with
UTF-8-sig → charset-normalizer → chardet → lossy-UTF-8 detection), `factory.py`
(`parse_document(path)` dispatch by extension), `errors.py` (typed
`UnsupportedFormatError` / `CorruptedFileError` / `EmptyDocumentError`). Dep added:
`python-docx`. Tests: `tests/test_document_parser.py`. Borrowed CatRAG's UTF-8 handling.

**Original plan:** robust readers for **PDF, Word, Markdown, Text** with UTF-8 detection and
corrupt-file handling. Reference: **CatRAG** patterns; implement with **PyMuPDF** (PDF) +
**python-docx** (docx).

Steps:
1. Fetch & analyze CatRAG parser/chunking/cleaning code (post-approval).
2. `services/document_parser/` (package):
   - `base.py` — `ParsedDocument` dataclass (`text`, `metadata`, `page_count`, `source_path`) +
     `BaseReader` interface.
   - `pdf_reader.py` — PyMuPDF (`fitz`) text extraction, per-page, catch malformed/encrypted.
   - `docx_reader.py` — python-docx paragraphs/tables.
   - `markdown_reader.py` / `text_reader.py` — encoding sniff via `charset-normalizer`/`chardet`,
     decode as UTF-8 with `errors='replace'` fallback.
   - `factory.py` — dispatch by extension to the right reader; raise typed
     `UnsupportedFormatError` / `CorruptedFileError`.
3. Error model: custom exceptions in `document_parser/errors.py`; empty-text / non-extractable
   (e.g. scanned-image PDF) surfaced as actionable errors (SRS troubleshooting §2.6).
4. Unit tests in `backend/tests/` with tiny fixture files per format + a corrupt/empty case.

**Acceptance:** each format returns clean UTF-8 text; corrupt/encrypted/oversize/unsupported
inputs raise typed errors (no crashes); tests green.

---

### TS-06 — Preprocessing & semantic chunking  ✅ DONE (2026-10-16)
**As-built:** `services/text_processor/` — `cleaner.py` (`clean_text`: NFC normalize, unify
newlines, strip Unicode control/format chars by category [language-agnostic, keeps Vietnamese],
de-hyphenate PDF line-wraps, collapse whitespace; idempotent) and `chunker.py` (`chunk_text` →
`Chunk{index,text,char_count,source}`: dependency-free recursive splitter paragraph→line→
sentence→word→char + overlapping merge, size/overlap from `Config` 500/50, injectable).
`services/ingestion_pipeline.py` (`ingest_file` = parse→clean→chunk → `IngestionResult`).
Tests: `tests/test_text_processor.py`. Kept case/punctuation (LLM stage) unlike CatRAG's
lowercase+strip (embedding stage). NOTE: char spans dropped as unreliable after cleaning; chunks
keyed by `index` — add spans later if traceability needs them.

**Original plan:** clean raw text (strip junk/control chars, normalize whitespace/unicode) and
split into overlapping chunks ready for the LLM/ontology stage.

Steps:
1. `services/text_processor/cleaner.py`:
   - Unicode NFC normalization, control-char/junk removal, whitespace/newline collapse,
     de-hyphenation of PDF line breaks, page-header/footer noise trimming — mirroring CatRAG.
2. `services/text_processor/chunker.py`:
   - Semantic-ish splitting (paragraph/sentence boundaries) with
     `DEFAULT_CHUNK_SIZE=500` / `DEFAULT_CHUNK_OVERLAP=50` from `Config`; return
     `Chunk{index, text, char_span, source}`. Make size/overlap params injectable.
3. Thin pipeline `services/ingestion_pipeline.py`: `parse → clean → chunk`, callable from the
   `POST /api/projects` flow (or a dedicated `POST /api/projects/<id>/ingest`).
4. Tests: cleaning idempotency, chunk count/overlap correctness, boundary conditions
   (empty text, text shorter than one chunk, very long single paragraph).

**Acceptance:** given a parsed document, pipeline yields deterministic, overlapping, clean
chunks; unit tests cover cleaning + chunking invariants.

---

## 5. Dependencies to add (pending decision #2)
- Backend: `python-docx` (docx) — add to `pyproject.toml` **and** `requirements.txt`, then
  `uv sync`. (Docling only if you choose it over python-docx.)
- Frontend (TS-03): `next`, `react`, `tailwindcss`, `shadcn/ui` + Radix primitives, `zustand`,
  a dropzone lib (or a lightweight custom dropzone).

## 6. Explicitly out of scope for this plan
- Multi-agent negotiation (Module 3.0), Temporal Memory sync (4.0), Artifact refinement (5.0),
  inspection (6.0), Redis queue/LiteLLM gateway wiring, auth, and full TS-08 simulation APIs
  beyond the minimal project-create + graph-read surface needed by TS-04.

---

## 7. Suggested execution order after approval
1. TS-03 (frontend skeleton) — independent, start immediately.
2. TS-05 + TS-06 (backend parsing/chunking) — independent of UI; proceed in parallel with #1.
3. TS-04 backend API surface — then TS-04 UI **once the 2 screenshots arrive**.
