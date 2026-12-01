<div align="center">

# DocuWriter

**Fill your corporate templates (DAT, SOWs, RFPs, contracts) with LLMs in seconds — keep the formatting intact.**

[![CI](https://github.com/BradleyG2004/DocuWriter/actions/workflows/ci.yml/badge.svg)](https://github.com/BradleyG2004/DocuWriter/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-0A0A0A)
![FastAPI](https://img.shields.io/badge/FastAPI-backend-0A0A0A)
![Vanilla JS](https://img.shields.io/badge/UI-vanilla%20ES%20modules-0A0A0A)
![Ollama or OpenAI](https://img.shields.io/badge/LLM-Ollama%20%7C%20OpenAI-FF6B35)
![Conventional Commits](https://img.shields.io/badge/commits-conventional-0A0A0A)

<img src="docs/screenshots/filled-light.png" alt="DocuWriter filling a Technical Architecture Document with llama3.1, with RAG confidence badges per zone" width="900">

</div>

## The problem

Every consulting firm, integrator and procurement team keeps a drawer of Word templates: technical
architecture documents, statements of work, RFP answers, contracts, purchase orders. Filling one means
reading specs, policies and emails, then copy-pasting facts into the right cells — for hours — without
breaking the house style.

Generic chat assistants don't help much: they rewrite the whole document, lose the layout, and give no
hint of which sentences come from your sources and which ones were invented.

## The solution

DocuWriter keeps **your** template and only fills the zones you marked with `<here>instruction</here>`:

1. **Drop** a `.docx` / `.pdf` template and your reference documents (or load one from the library).
2. **Fill with AI**: each zone is answered from the most relevant passages of your documents (BM25 retrieval),
   streamed batch by batch.
3. **Review**: every zone carries a **RAG confidence badge** — green when the answer is grounded in your
   context, red when the model had nothing to go on and you must check it.
4. **Preview & download** the completed file: same styles, fonts, tables and pages as the original.

Runs fully on-premise with **Ollama** (default: `llama3.1`), or with any OpenAI-compatible API.

## Screenshots

| Light | Dark |
| --- | --- |
| <img src="docs/screenshots/empty-light.png" alt="Empty state" width="440"> | <img src="docs/screenshots/filled-dark.png" alt="Filled document in dark mode" width="440"> |
| <img src="docs/screenshots/filling-light.png" alt="Streaming fill in progress" width="440"> | <img src="docs/screenshots/preview-dark.png" alt="Preview of the final document" width="440"> |

All screenshots are real runs of the bundled DAT Cloud demo with `llama3.1` on Ollama. In the filled view, the
**Disaster recovery** zone is flagged *Low context — review carefully*: the reference documents say nothing
about RTO/RPO, and the model indeed made the targets up. That is exactly what the badge is for.

## Features

- **Semantic zones** — zones are named after their section (`4. Security`), the instruction shows on hover,
  a click scrolls the document to the zone with a pulse.
- **Streamed generation** — `POST …/fill-stream` (Server-Sent Events) fills zones batch by batch with a live
  progress bar; table rows are never split across prompts and zones the model skipped are re-asked once.
- **RAG confidence badges** — normalised top BM25 score per zone, bucketed into high / moderate / low,
  with the grounding document named in the zone editor.
- **Review loop** — edit any proposal by hand, regenerate a single zone, or leave review feedback and
  regenerate all commented zones in one click.
- **Faithful output** — DOCX runs keep their style; PDF zones are rewritten in place with PyMuPDF.
  Preview before download (DOCX → HTML in a sandboxed iframe, PDF → page images).
- **Resilient** — sessions are persisted in SQLite and survive restarts (`?s=<session>` resumes);
  if the model is down you get a clear *Ollama unavailable* toast with **Retry**, never an endless spinner.
- **Template library** — DAT Cloud platform, service agreement, product spec (PRD) and purchase order,
  each with sample reference documents.
- **Polished UI** — Geist typography, light/dark themes (WCAG AA contrast checked with axe-core),
  spring animations, no framework and no build step.

## Quickstart

### Docker (recommended)

```bash
docker compose up --build        # pulls llama3.1 on first run (~4.7 GB), then serves the app
open http://localhost:8000       # click "Load the DAT Cloud demo", then "Fill with AI"
```

Sessions are stored in `./data` (SQLite + uploaded files), mounted into the container.

### Local Python

```bash
pip install -r requirements.txt  # installs the package in editable mode
ollama pull llama3.1             # or set LLM_PROVIDER=openai and OPENAI_API_KEY
uvicorn docuwriter.web:app --host 0.0.0.0 --port 8000
```

## How it works

```mermaid
flowchart LR
    subgraph Browser["Browser — vanilla ES modules"]
        UI[Viewer · zones panel · preview modal]
    end
    subgraph API["FastAPI — docuwriter.web"]
        Routes[Sessions & targets API]
        Fill[Batch planner<br/>row-aware batches]
    end
    UI -- REST / SSE --> Routes
    Routes --> Parser[Parsers<br/>DOCX · PDF]
    Routes --> Store[(SQLite<br/>data/docuwriter.db)]
    Routes --> Files[(data/sessions/&lt;id&gt;/)]
    Routes --> Fill
    Fill --> BM25[BM25 retriever<br/>context + confidence]
    Fill --> LLM{{CompletionProvider}}
    LLM --> Ollama[Ollama · llama3.1]
    LLM --> OpenAI[OpenAI-compatible]
    Routes --> Writer[Writers<br/>style-preserving DOCX · in-place PDF]
    Writer --> Preview[Preview<br/>mammoth · PyMuPDF]
```

```mermaid
sequenceDiagram
    participant UI
    participant API
    participant BM25
    participant LLM
    UI->>API: POST /targets/{doc}/fill-stream
    API-->>UI: started (batches)
    loop each batch (table rows kept whole)
        API-->>UI: batch_started
        API->>BM25: top passages for the batch
        API->>LLM: summary + passages + zones (JSON mode)
        LLM-->>API: replacements
        API->>LLM: skipped zones, once
        API->>BM25: confidence per zone
        API-->>UI: batch_completed (text + badge)
    end
    API-->>UI: done
```

### RAG confidence

For each zone the retriever builds a query from the deepest section title and the instruction (stop-words and
instruction verbs like *Describe* removed), scores every context chunk with Okapi BM25, and divides the best
score by the number of query terms. Thresholds were calibrated on the DAT demo with
`scripts/calibrate_rag.py`:

| Bucket | Score | Demo zones |
| --- | --- | --- |
| 🟢 High context | ≥ 0.65 | Observability (0.91), Security (0.71) |
| 🟠 Moderate context | 0.18 – 0.65 | Data persistence, Hosting, Interfaces |
| 🔴 Low context — review carefully | < 0.18 | Overview (0.16), Disaster recovery (0.15) |

It is a lexical signal: it tells reviewers where the sources are thin, not whether the sentence is true.
Override with `RAG_HIGH_THRESHOLD` / `RAG_LOW_THRESHOLD`.

## API

| Method | Route | Purpose |
| --- | --- | --- |
| `GET` | `/api/config/llm` | Active provider, model, endpoint (never the API key) |
| `GET` | `/api/templates` | Template library |
| `POST` | `/api/templates/{id}/sessions` | New session from a library template |
| `POST` | `/api/sessions` · `/api/sessions/demo` | New empty / demo session |
| `GET` | `/api/sessions/{id}` | Session state (resume after reload or restart) |
| `POST` | `/api/sessions/{id}/context-files` · `/target-files` | Upload `.docx` / `.pdf` |
| `POST` | `/api/sessions/{id}/targets/{doc}/fill` · `/fill-stream` | Fill all (or `{"only_commented": true}`) zones |
| `POST` / `PATCH` / `DELETE` | `/api/sessions/{id}/targets/{doc}/markers[/{marker}]` | Add, edit (text, feedback), delete zones |
| `POST` | `/api/sessions/{id}/targets/{doc}/markers/{marker}/regenerate` | Regenerate one zone |
| `GET` | `/api/sessions/{id}/targets/{doc}/preview` | Rendered final document |
| `POST` | `/api/sessions/{id}/targets/{doc}/validate` · `/reopen` | Validation workflow |
| `GET` | `/api/sessions/{id}/targets/{doc}/download` · `/tagged-template` | Completed file · reusable tagged template |

LLM failures return **HTTP 502** `{"error": "llm_unavailable", "message", "provider", "retryable": true}`;
on the SSE route the same payload is sent as an `error` event.

## Configuration

See [.env.example](.env.example). Main variables: `LLM_PROVIDER` (`ollama` | `openai`), `OLLAMA_HOST`,
`OLLAMA_MODEL`, `OPENAI_BASE_URL`, `OPENAI_API_KEY`, `OPENAI_MODEL`, `BATCH_SIZE`, `MAX_CONTEXT_CHARS`,
`CHUNK_SIZE_CHARS`, `HIGHLIGHT_REPLACEMENTS`, `RAG_HIGH_THRESHOLD`, `RAG_LOW_THRESHOLD`,
`DOCUWRITER_DATA_DIR` (default `./data`). Sessions untouched for 30 days are purged at startup.

## Development

```bash
docker compose --profile dev run --rm dev pytest                        # 33 tests, no Python needed on the host
docker compose --profile dev run --rm dev ruff check src tests scripts
docker compose --profile dev run --rm dev python scripts/calibrate_rag.py
docker compose --profile dev run --rm dev python scripts/build_templates.py   # regenerate the template library
git config core.hooksPath .githooks                       # Conventional Commits + ruff hooks
```

Browser end-to-end run (mock model, Chromium): `python tests/e2e_user_simulation.py`
(needs `pip install playwright && playwright install chromium`).

```text
src/docuwriter/
├── web.py            # FastAPI app: sessions, batching, SSE, preview, library
├── persistence.py    # SQLite session store (schema.sql)
├── retriever.py      # BM25 retrieval + RAG confidence
├── llm_client.py     # Ollama / OpenAI-compatible providers, LLMError
├── parser.py · pdf_parser.py   # DOCX / PDF zones and reader blocks
├── writer.py · pdf_writer.py   # style-preserving output
├── preview.py        # mammoth (DOCX) / PyMuPDF (PDF) rendering
├── library.py        # bundled templates (templates/)
└── static/           # index.html, styles.css, app.js + js/ modules, Geist font
```

See [CHANGELOG.md](CHANGELOG.md) for this release and [TODO.md](TODO.md) for what is deliberately out of scope.
