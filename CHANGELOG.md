# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Conventional Commits](https://www.conventionalcommits.org/).

## [0.2.0] — 2026-12-01 · Sprint "Mistral Applied AI Hackathon"

### Added
- **SQLite persistence** (`persistence.py`, `schema.sql`): sessions, context documents, targets, markers and
  replacements survive restarts; uploads live in `data/sessions/<id>/`; sessions idle for 30 days are purged
  at boot; `GET /api/sessions/{id}` and `?s=<id>` resume a session.
- **LLM error handling**: providers raise `LLMError`; routes answer HTTP 502
  `{"error": "llm_unavailable", "message", "provider", "retryable"}` (SSE: in-band `error` event);
  the UI shows an "Ollama unavailable" toast with Retry.
- **RAG confidence** per zone (normalised top BM25 score → high / moderate / low badge, grounding source),
  thresholds calibrated on the demo (`scripts/calibrate_rag.py`, `RAG_HIGH_THRESHOLD`, `RAG_LOW_THRESHOLD`).
- **Streaming per batch** on `/fill-stream` (`started`, `batch_started`, `batch_completed`, `done`), LLM calls
  moved off the event loop.
- **Document preview** `GET …/preview` (DOCX → HTML via mammoth, PDF → PNG pages via PyMuPDF) and preview
  modal with validate & download.
- `GET /api/config/llm` and the "Powered by Ollama · llama3.1" top-bar badge.
- **Template library** (`GET /api/templates`, `POST /api/templates/{id}/sessions`): DAT Cloud platform,
  service agreement, product spec, purchase order — each with sample context documents
  (`scripts/build_templates.py`). Example inputs/output in `examples/purchase-order/`.
- Review feedback per zone and "Regenerate commented (N)".
- `POST …/markers/{id}/regenerate` and `GET …/tagged-template` (multi-document replacements of legacy routes).
- Tooling: `pyproject.toml`, ruff, `.pre-commit-config.yaml`, dependency-free `.githooks/`, Docker `dev`
  profile, CI running ruff + pytest. Browser E2E (`tests/e2e_user_simulation.py`) rewritten for the new UI.

### Changed
- **New UI** (Geist, light/dark, three-zone layout, empty state, semantic zone names, scroll + pulse,
  spring animations). Vanilla ES modules, no build step. Fonts served locally.
- Demo DAT Cloud translated to English and enriched (9 zones, interfaces table).
- Review comments are now sent to the model and cleared once applied.
- Batching keeps table rows together; zones skipped by the model are requested once more.
- Validation uses the interactive DOCX writer, so user-drawn zones are applied too.
- Editing a validated document moves it back to review (no stale download).

### Removed
- **BREAKING** legacy single-document API: `POST /api/sessions` (upload variant), `/api/sessions/init`,
  `/api/sessions/{id}/markers*`, `/regenerate-marker`, `/export-final`, `/export-template`,
  `/download/{filename}`, `/generate`, `/generate-stream`. Use the `/targets/{doc_id}/…` routes.
- Handwritten "sketchbook" landing, Patrick Hand font (Google Fonts) and PNG icons.

### Fixed
- `<here>` markup leaking into prompts through the document summary.
- RAG confidence used the whole section path (parser separator is ` / `), diluting every query.
- Unused imports flagged by ruff.
