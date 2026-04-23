# Contract Clause Extractor

A FastAPI service that ingests legal contract files (PDF/DOCX), uses an LLM to
extract the document's clauses and high-level metadata, stores everything in
PostgreSQL, and exposes REST endpoints to submit documents and fetch results.

Built as a take-home assignment for Chamelio.

## Architecture

```mermaid
flowchart LR
    C[Client] -->|POST /api/extract multipart| API[FastAPI app]
    API -->|insert Document pending| DB[(PostgreSQL)]
    API -->|202 document_id| C
    API -.schedule.-> BG[BackgroundTask]
    BG -->|parse| P[pypdf / python-docx]
    BG -->|structured output| LLM[OpenAI gpt-4o-mini]
    BG -->|update status + clauses| DB
    C -->|GET /api/extractions/id| API
    API -->|read| DB
```

**Flow**
1. `POST /api/extract` validates MIME/extension/size, persists a `Document`
   row with `status=pending`, and schedules a FastAPI `BackgroundTask`.
   Responds immediately with `202` and the `document_id`.
2. The background task parses the file to plain text, calls OpenAI with
   [Structured Outputs](https://platform.openai.com/docs/guides/structured-outputs)
   (the response is validated against the `ExtractionResult` Pydantic schema),
   and writes metadata + clauses to the DB, flipping status to `completed`
   (or `failed` with an error message).
3. The client polls `GET /api/extractions/{document_id}` for the final result.

## Endpoints

| Method | Path                                | Purpose                                   |
| ------ | ----------------------------------- | ----------------------------------------- |
| GET    | `/api/health`                       | Liveness check                            |
| POST   | `/api/extract`                      | Submit a contract (PDF/DOCX), returns 202 (new) or 200 (already submitted) |
| GET    | `/api/extractions/{document_id}`    | Fetch document + clauses + status         |
| GET    | `/api/extractions?page=1&size=20`   | Paginated list (no clause bodies)         |

Interactive OpenAPI docs at `/docs` once the app is running.

### Example

```bash
# Submit
curl -s -X POST http://localhost:8000/api/extract \
  -F "file=@Python TakeHome task/DELACE (PTY) LTD-Sales - RoW Non-Disclosure Agreement (NDA) (091123).pdf"
# -> {"document_id":"...","status":"pending","existing":false}

# Re-submitting the exact same file is idempotent: same id, existing=true,
# no new extraction is started (unless the previous run had failed, in which
# case it is re-queued automatically).

# Poll
curl -s http://localhost:8000/api/extractions/<id> | jq .
```

## Quickstart

### With Docker (recommended)

```bash
cp .env.example .env
# edit .env and set OPENAI_API_KEY
docker compose up --build
```

The API is then reachable at http://localhost:8000.

### Locally (venv + SQLite for dev, or external Postgres)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
# For quick local dev without Postgres, set:
#   DATABASE_URL=sqlite+aiosqlite:///./contracts.db
export OPENAI_API_KEY=sk-...
uvicorn app.main:app --reload
```

### Demo script

With the API running and a real `OPENAI_API_KEY` set:

```bash
python demo/demo.py "Python TakeHome task/DELACE (PTY) LTD-Sales - RoW Non-Disclosure Agreement (NDA) (091123).pdf"
```

The script uploads the file, polls until the extraction completes, and prints
the document metadata plus the first five clauses.

### Insomnia collection

A ready-to-import [Insomnia](https://insomnia.rest/) collection lives at
`insomnia/Contract Clause Extractor.insomnia.json`. In Insomnia, open the
application menu → **Import** → **From File** and select that JSON. It contains:

- a **Local** environment (`baseUrl`, `document_id`),
- a *Happy path* folder (Health, Submit contract, Get extraction by id,
  List extractions),
- a *Negative cases* folder (415 unsupported type, 404 unknown id).

**Flow**: attach a PDF/DOCX to **Submit contract**, copy the returned
`document_id` into the `document_id` env variable, then hit **Get extraction
by id** (re-send to poll).

### Tests

Tests are hermetic — they use an isolated SQLite database and a fake LLM
extractor, so no network or OpenAI key is needed.

```bash
pytest
```

## Project layout

```
app/
  main.py              # FastAPI app + lifespan (init DB)
  core/config.py       # pydantic-settings
  api/
    deps.py            # DB session dependency
    routes/extractions.py
  db/
    base.py            # async engine, session, Base, init_db
    models.py          # Document, Clause (+ DocumentStatus enum)
  schemas/             # Pydantic schemas (clause, document, common)
  services/
    parsers.py         # PDF/DOCX -> text
    llm.py             # OpenAI Structured Outputs extractor
    extraction.py      # orchestrator used by BackgroundTasks
tests/                 # pytest (parsers + e2e API with fake LLM)
demo/demo.py           # end-to-end demo
Dockerfile
docker-compose.yml     # app + postgres
```

## Design decisions & tradeoffs

- **FastAPI + Pydantic v2** — natural fit; Pydantic models double as the
  DB-facing schemas *and* the JSON schema the LLM must match.
- **Async background task via `BackgroundTasks`** — keeps this exercise to a
  single process with no extra infra. For production I'd move to a proper
  queue (Celery / arq / Redis Streams) so the worker is horizontally
  scalable, crash-safe, and retriable. The `services/extraction.py`
  orchestrator is already written to be queue-agnostic.
- **PostgreSQL via docker-compose** for production-realistic storage; the
  app also transparently supports SQLite (via `aiosqlite`) which is what
  the tests use. Switching is just a `DATABASE_URL` change.
- **SQLAlchemy 2.x async + `create_all` on startup.** I'd add Alembic
  migrations in a real project — easy to bolt on.
- **OpenAI Structured Outputs** — we hand the SDK a Pydantic model
  (`ExtractionResult`) and get back validated, typed JSON. This removes an
  entire class of "LLM returned invalid JSON" bugs without a custom parser.
- **Single-shot LLM call, with truncation above ~60k chars.** Simple and
  fast; accurate for most contracts. Chunking + map/reduce is the obvious
  next step for very long contracts (see "Future work").
- **Clause `clause_type` as a free-form string** (with a recommended
  vocabulary in the prompt). Contracts vary; forcing a rigid enum leads
  to everything becoming "other". A light taxonomy + downstream
  normalisation is easier to evolve.
- **`doc_metadata` as JSON(B)** — the exact shape of useful metadata will
  evolve. JSON is pragmatic; we still validate it through a Pydantic model
  (`DocumentMetadata`) on the way in and out.
- **No auth / tenancy** — out of scope; noted below.

## Assumptions

- English-language contracts.
- Input files under 20 MB (configurable via `MAX_FILE_SIZE_MB`).
- Single-shot extraction is acceptable; contracts larger than ~60k chars get
  truncated with a logged warning.
- A single-process background executor is acceptable for a take-home demo
  (state lives in Postgres; a restart mid-job would leave a `processing`
  row orphaned — a reaper + queue would fix that in production).

## What I'd improve with more time

- **Queue-based worker** (Celery/arq) for retries, back-pressure, and
  horizontal scaling; reaper for stuck `processing` rows.
- **Chunking + map-reduce** over very long contracts; section-aware
  chunking by headings.
- **Alembic migrations** instead of `create_all`.
- **AuthN/Z** (API keys or OIDC) and per-tenant isolation.
- **Observability**: OpenTelemetry traces across parse/LLM/DB, structured
  logs, request metrics, LLM cost/latency metrics.
- **Eval harness** against the provided sample contracts: golden clauses
  + similarity scoring so prompt/model changes can be regression-tested.
- **Clause-level embeddings** (pgvector) so users can search clauses across
  contracts — the natural next feature for a product like Chamelio.
- **Rate limiting + content-sniffing** (libmagic) to harden uploads.

## AI-assisted development

This project was scaffolded with GitHub Copilot CLI (Claude Opus 4.7). The
AI handled most of the typing, while I drove the decisions:

- **Clarifying questions up front** — before writing code, the agent asked
  which LLM provider, sync vs. async job model, DB choice, background
  executor, and supported formats.
- **Structured Outputs prompt** — iterated on the system prompt so the
  clause taxonomy is recommended rather than rigidly enumerated, `parties`
  defaults to `[]`, and unknown fields can be `null`.
- **Pitfalls the AI caught**
  - Initial code assigned `doc.clauses = [...]` which triggered an async
    lazy-load (`MissingGreenlet`). Fixed by inserting `Clause` rows with
    `document_id` directly instead of going through the relationship.
  - `pool_pre_ping=True` interacts badly with `aiosqlite`; disabled for
    SQLite, kept for Postgres.
  - N+1 in the list endpoint: clause counts are fetched in a single
    `GROUP BY` query instead of per-document.
- **Tests** — a `FakeExtractor` is injected so the full HTTP path is
  exercised end-to-end without network access or an OpenAI key.
