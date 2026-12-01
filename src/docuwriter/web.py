"""FastAPI application: multi-document sessions for filling templates."""

from dataclasses import asdict, dataclass, replace
import json
import os
from pathlib import Path
import re
import shutil
from typing import Any, AsyncIterator
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .config import Settings
from .demo import build_demo_workspace
from .llm_client import (
    LLMError,
    build_document_context_with_ai,
    create_provider,
    detect_zones_with_ai,
)
from .models import (
    ContextDocumentState,
    InteractiveMarker,
    Placeholder,
    ReplacementPair,
    Session,
    TargetDocumentState,
)
from .parser import load_context_chunks, serialize_document_for_reader
from .library import get_template, list_templates
from .persistence import SessionStore
from .preview import render_preview
from .retriever import BM25ContextRetriever
from .writer import (
    apply_interactive_replacements_to_docx,
    apply_replacements_to_document,
    export_tagged_template_document,
)

SUPPORTED_SUFFIXES = {".docx", ".pdf"}
# JSON request bodies are free-form objects coming from the browser.
JsonBody = dict[str, Any]


SESSION_TTL_DAYS = 30
SESSION_ID_PATTERN = re.compile(r"[0-9a-f]{32}")


def _settings(session: Session) -> Settings:
    """Environment settings with directories pinned to the session's workspace."""
    root = session.root
    return replace(Settings.from_env(root), root_dir=root, context_dir=root / "context",
                   tocomplete_dir=root / "tocomplete", output_dir=root / "output")


def _default_data_dir() -> Path:
    return Path(os.getenv("DOCUWRITER_DATA_DIR", "data")).resolve()


def _session_payload(session: Session) -> JsonBody:
    return {
        "session_id": session.session_id,
        "context_docs": [asdict(item) for item in session.context_docs],
        "target_docs": [asdict(item) for item in session.target_docs],
        "validated_docs": [asdict(item) for item in session.target_docs if item.status == "validated"],
    }


def _placeholder(marker: InteractiveMarker, for_llm: bool = False) -> Placeholder:
    """Convert a UI marker to the placeholder model used by retriever, LLM and writers.

    With ``for_llm`` the reviewer comments are appended to the instruction so that
    regenerating a commented marker actually takes the feedback into account.
    """
    hint = marker.user_instruction
    if for_llm and marker.review_comments:
        hint += "\nReviewer feedback to apply: " + " | ".join(marker.review_comments)
    return Placeholder(
        marker.marker_id, marker.section_path, hint, marker.raw_tag, marker.location_type,
        marker.paragraph_index, marker.table_coords, marker.page_number, marker.bbox,
        marker.mode, marker.start_offset, marker.end_offset,
    )


def _llm_error_body(error: LLMError) -> JsonBody:
    return {"error": "llm_unavailable", "message": error.message,
            "provider": error.provider, "retryable": error.retryable}


def _sse(event: JsonBody) -> str:
    return f"data: {json.dumps(event)}\n\n"


def _check_suffix(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise HTTPException(status_code=415, detail="Only .docx and .pdf are supported")
    return suffix


def _ingest_context(session: Session, path: Path) -> None:
    serialized = serialize_document_for_reader(path)
    chunks = [chunk for chunk in load_context_chunks(path.parent, _settings(session).chunk_size_chars)
              if chunk.source_file == path.name]
    excerpt = "\n".join(chunk.text for chunk in chunks)
    session.context_docs.append(ContextDocumentState(
        uuid4().hex, path.name, path.suffix.lower().lstrip("."),  # type: ignore[arg-type]
        len(chunks), excerpt[:1000], serialized.get("blocks", []), str(path),
    ))


def _ingest_target(session: Session, path: Path) -> None:
    serialized = serialize_document_for_reader(path)
    session.target_docs.append(TargetDocumentState(
        uuid4().hex, path.name, path.suffix.lower().lstrip("."),  # type: ignore[arg-type]
        blocks=serialized.get("blocks", []), markers=detect_zones_with_ai(path), source_path=str(path),
    ))


def _find_target(session: Session, doc_id: str) -> TargetDocumentState:
    target = next((item for item in session.target_docs if item.doc_id == doc_id), None)
    if target is None:
        raise HTTPException(status_code=404, detail="Unknown target document")
    return target


def _marker_index(target: TargetDocumentState, marker_id: str) -> int:
    index = next((i for i, item in enumerate(target.markers) if item.marker_id == marker_id), None)
    if index is None:
        raise HTTPException(status_code=404, detail="Unknown marker")
    return index


@dataclass(frozen=True)
class FillJob:
    """Everything needed to fill a target batch by batch."""

    settings: Settings
    retriever: BM25ContextRetriever
    summary: str
    batches: list[list[str]]  # marker ids, in document order


def _plan_fill(session: Session, target: TargetDocumentState, marker_ids: list[str]) -> FillJob:
    settings = _settings(session)
    context = "\n".join(item.preview_excerpt for item in session.context_docs)
    target.generated_context_summary = build_document_context_with_ai(target.blocks, context)
    return FillJob(
        settings,
        BM25ContextRetriever(load_context_chunks(settings.context_dir, settings.chunk_size_chars)),
        target.generated_context_summary,
        _batches(target, marker_ids, max(1, settings.batch_size)),
    )


def _batches(target: TargetDocumentState, marker_ids: list[str], size: int) -> list[list[str]]:
    """Pack zones into batches of at most ``size`` without splitting a table row.

    The cells of one row (description, quantity, price, total...) only make sense
    together; split across two prompts, small models mix values between rows.
    """
    by_id = {marker.marker_id: marker for marker in target.markers}
    units: list[list[str]] = []
    for marker_id in marker_ids:
        coords = by_id[marker_id].table_coords
        row = coords[:2] if coords else None
        previous = by_id[units[-1][-1]].table_coords if units else None
        if row is not None and previous is not None and previous[:2] == row:
            units[-1].append(marker_id)
        else:
            units.append([marker_id])
    batches: list[list[str]] = []
    for unit in units:
        if batches and len(batches[-1]) + len(unit) <= size:
            batches[-1].extend(unit)
        else:
            # A row wider than the batch size still gets its own batches.
            batches.extend(unit[start:start + size] for start in range(0, len(unit), size))
    return batches


def _run_batch(job: FillJob, target: TargetDocumentState, marker_ids: list[str]) -> list[InteractiveMarker]:
    """Ask the model for one batch; return the markers that received a proposal."""
    wanted = set(marker_ids)
    markers = [marker for marker in target.markers if marker.marker_id in wanted]
    placeholders = [_placeholder(marker, for_llm=True) for marker in markers]
    if not placeholders:
        return []
    context = job.summary + "\n" + job.retriever.retrieve_for_batch(placeholders, job.settings.max_context_chars)
    provider = create_provider(job.settings)
    pairs, _ = provider.complete_batch(context, placeholders)
    proposals = {pair.placeholder_id: pair.proposed_replacement for pair in pairs}
    skipped = [placeholder for placeholder in placeholders if placeholder.placeholder_id not in proposals]
    if skipped:
        # Small models sometimes drop entries from the JSON list: ask once more for those only.
        retry_context = job.summary + "\n" + job.retriever.retrieve_for_batch(skipped, job.settings.max_context_chars)
        retried, _ = provider.complete_batch(retry_context, skipped)
        proposals.update({pair.placeholder_id: pair.proposed_replacement for pair in retried})
    updated: list[InteractiveMarker] = []
    for index, marker in enumerate(target.markers):
        if marker.marker_id not in proposals:
            continue
        score, chunk = job.retriever.confidence(_placeholder(marker))
        target.markers[index] = replace(
            marker, proposed_replacement=proposals[marker.marker_id], rag_score=round(score, 3),
            rag_confidence=job.settings.rag_confidence(score), rag_source=chunk.source_file if chunk else "",
            review_comments=[],  # the feedback was sent with this generation: it is now resolved
        )
        updated.append(target.markers[index])
    return updated


def _render_output(session: Session, target: TargetDocumentState, output: Path) -> None:
    """Write ``output`` = source document with every proposed replacement applied."""
    source = Path(target.source_path)
    placeholders = [_placeholder(marker) for marker in target.markers]
    pairs = [ReplacementPair(marker.marker_id, marker.section_path, marker.location_type,
                             marker.raw_tag, marker.proposed_replacement)
             for marker in target.markers if marker.proposed_replacement]
    highlight = _settings(session).highlight_replacements
    if source.suffix.lower() == ".docx":
        # Handles both <here> tags and user-drawn markers (selection, insert_after, table cells).
        apply_interactive_replacements_to_docx(source, output, placeholders, pairs, highlight)
    else:
        apply_replacements_to_document(source, output, placeholders, pairs, highlight)


def create_app(data_dir: Path | None = None) -> FastAPI:
    """Build the app. Sessions live in ``data_dir`` (default: $DOCUWRITER_DATA_DIR or ./data)."""
    app = FastAPI(title="DocuWriter")
    data_dir = (data_dir or _default_data_dir()).resolve()
    sessions_dir = data_dir / "sessions"
    store = SessionStore(data_dir / "docuwriter.db")
    sessions: dict[str, Session] = {}  # hot cache; SQLite is the source of truth
    static_dir = Path(__file__).parent / "static"
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    # TTL garbage collection runs once at boot (no cron needed for a single-node app).
    for expired_id in store.purge_older_than(SESSION_TTL_DAYS):
        shutil.rmtree(sessions_dir / expired_id, ignore_errors=True)

    @app.exception_handler(LLMError)
    async def llm_error_handler(_: Request, error: LLMError) -> JSONResponse:
        return JSONResponse(status_code=502, content=_llm_error_body(error))

    @app.get("/api/config/llm")
    def llm_config() -> JsonBody:
        """Active provider and model for the top-bar badge. Never exposes API keys."""
        settings = Settings.from_env(data_dir)
        is_ollama = settings.llm_provider == "ollama"
        return {
            "provider": settings.llm_provider,
            "model": settings.ollama_model if is_ollama else settings.openai_model,
            "base_url": settings.ollama_host if is_ollama else settings.openai_base_url,
            "rag_thresholds": {"high": settings.rag_high_threshold, "low": settings.rag_low_threshold},
        }

    def get_session(session_id: str) -> Session:
        # The id becomes a directory name: reject anything that is not a uuid4 hex.
        if not SESSION_ID_PATTERN.fullmatch(session_id):
            raise HTTPException(status_code=404, detail="Unknown session")
        session = sessions.get(session_id) or store.load(session_id, sessions_dir / session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Unknown session")
        sessions[session_id] = session
        return session

    def new_session() -> Session:
        session_id = uuid4().hex
        root = sessions_dir / session_id
        for name in ("context", "tocomplete", "output"):
            (root / name).mkdir(parents=True, exist_ok=True)
        session = Session(session_id, root)
        sessions[session_id] = session
        return session

    def saved(session: Session) -> JsonBody:
        store.save(session)
        return _session_payload(session)

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(static_dir / "index.html")

    @app.post("/api/sessions")
    def create_session() -> JsonBody:
        return saved(new_session())

    @app.post("/api/sessions/demo")
    def create_demo_session() -> JsonBody:
        session = new_session()
        template, context_files = build_demo_workspace(session.root)
        for path in context_files:
            _ingest_context(session, path)
        _ingest_target(session, template)
        return saved(session)

    @app.get("/api/templates")
    def templates() -> list[dict[str, str | list[str]]]:
        return [item.to_json() for item in list_templates()]

    @app.post("/api/templates/{template_id}/sessions")
    def create_session_from_template(template_id: str) -> JsonBody:
        template = get_template(template_id)
        if template is None:
            raise HTTPException(status_code=404, detail="Unknown template")
        session = new_session()
        for source in template.context:
            _ingest_context(session, Path(shutil.copy(source, session.root / "context" / source.name)))
        _ingest_target(session, Path(shutil.copy(template.template, session.root / "tocomplete" / f"{template_id}.docx")))
        return saved(session)

    @app.get("/api/sessions/{session_id}")
    def read_session(session_id: str) -> JsonBody:
        return _session_payload(get_session(session_id))

    @app.post("/api/sessions/{session_id}/context-files")
    async def upload_context_files(session_id: str, files: list[UploadFile]) -> JsonBody:
        session = get_session(session_id)
        for upload in files:
            suffix = _check_suffix(upload.filename or "")
            path = session.root / "context" / Path(upload.filename or f"context{suffix}").name
            path.write_bytes(await upload.read())
            _ingest_context(session, path)
        return saved(session)

    @app.post("/api/sessions/{session_id}/target-files")
    async def upload_target_files(session_id: str, files: list[UploadFile]) -> JsonBody:
        session = get_session(session_id)
        for upload in files:
            suffix = _check_suffix(upload.filename or "")
            path = session.root / "tocomplete" / Path(upload.filename or f"target{suffix}").name
            path.write_bytes(await upload.read())
            _ingest_target(session, path)
        return saved(session)

    @app.post("/api/sessions/{session_id}/targets/{doc_id}/markers")
    def add_marker(session_id: str, doc_id: str, payload: JsonBody) -> JsonBody:
        session = get_session(session_id)
        target = _find_target(session, doc_id)
        marker = InteractiveMarker(
            str(payload.get("marker_id", payload.get("placeholder_id", uuid4().hex))),
            payload.get("section_path", ""), payload.get("user_instruction", ""),
            payload.get("raw_tag", ""), payload.get("location_type", "paragraph"),
            payload.get("page_number"), tuple(payload["bbox"]) if payload.get("bbox") else None,
            False, payload.get("mode", "selection"), payload.get("paragraph_index"),
            payload.get("start_offset"), payload.get("end_offset"),
            tuple(payload["table_coords"]) if payload.get("table_coords") else None,
            payload.get("color", "#FDE047"), payload.get("selected_text", ""),
        )
        target.markers.append(marker)
        store.save(session)
        return asdict(marker)

    @app.patch("/api/sessions/{session_id}/targets/{doc_id}/markers/{marker_id}")
    def patch_marker(session_id: str, doc_id: str, marker_id: str, payload: JsonBody) -> JsonBody:
        session = get_session(session_id)
        target = _find_target(session, doc_id)
        index = _marker_index(target, marker_id)
        marker = target.markers[index]
        comments = marker.review_comments
        if payload.get("review_comment"):
            comments = [*comments, str(payload["review_comment"])]
        if payload.get("clear_comments"):
            comments = []
        proposal = str(payload.get("proposed_replacement", marker.proposed_replacement))
        target.markers[index] = replace(
            marker,
            user_instruction=str(payload.get("user_instruction", marker.user_instruction)),
            proposed_replacement=proposal,
            color=str(payload.get("color", marker.color)),
            review_comments=comments,
        )
        if proposal != marker.proposed_replacement:
            # Hand-written text: the retrieval confidence no longer describes it.
            target.markers[index] = replace(target.markers[index], rag_score=None, rag_confidence=None, rag_source="")
            if target.status == "validated":
                target.status = "in_validation"  # the validated export is now stale
        store.save(session)
        return asdict(target.markers[index])

    @app.delete("/api/sessions/{session_id}/targets/{doc_id}/markers/{marker_id}")
    def delete_marker(session_id: str, doc_id: str, marker_id: str) -> dict[str, bool]:
        session = get_session(session_id)
        target = _find_target(session, doc_id)
        target.markers.pop(_marker_index(target, marker_id))
        store.save(session)
        return {"deleted": True}

    def run_batch(session: Session, target: TargetDocumentState, job: FillJob,
                  marker_ids: list[str]) -> list[InteractiveMarker]:
        """Fill one batch of zones, attach RAG confidence and persist. Blocking (LLM call)."""
        updated = _run_batch(job, target, marker_ids)
        store.save(session)
        return updated

    def finish_fill(session: Session, target: TargetDocumentState) -> None:
        target.status = "in_validation"
        target.iteration_count += 1
        store.save(session)

    def _selected_ids(target: TargetDocumentState, payload: JsonBody | None) -> list[str]:
        only_commented = bool((payload or {}).get("only_commented"))
        return [m.marker_id for m in target.markers if not only_commented or m.review_comments]

    @app.post("/api/sessions/{session_id}/targets/{doc_id}/fill")
    def fill_target(session_id: str, doc_id: str, payload: JsonBody | None = None) -> JsonBody:
        session = get_session(session_id)
        target = _find_target(session, doc_id)
        job = _plan_fill(session, target, _selected_ids(target, payload))
        markers = [marker for batch in job.batches for marker in run_batch(session, target, job, batch)]
        finish_fill(session, target)
        return {"status": target.status, "iteration_count": target.iteration_count,
                "generated_context_summary": target.generated_context_summary,
                "markers": [asdict(marker) for marker in markers],
                "replacements": [{"placeholder_id": m.marker_id, "proposed_replacement": m.proposed_replacement}
                                 for m in markers if m.proposed_replacement]}

    @app.post("/api/sessions/{session_id}/targets/{doc_id}/fill-stream")
    async def fill_target_stream(session_id: str, doc_id: str,
                                 payload: JsonBody | None = None) -> StreamingResponse:
        session = get_session(session_id)
        target = _find_target(session, doc_id)
        job = _plan_fill(session, target, _selected_ids(target, payload))

        async def events() -> AsyncIterator[str]:
            total = len(job.batches)
            yield _sse({"type": "started", "total_batches": total,
                        "total_markers": sum(map(len, job.batches)), "batches": job.batches})
            for index, batch in enumerate(job.batches, 1):
                yield _sse({"type": "batch_started", "batch_index": index, "total_batches": total,
                            "marker_ids": batch})
                try:
                    markers = await run_in_threadpool(run_batch, session, target, job, batch)
                except LLMError as error:
                    # Headers (200) are already sent once streaming starts: report in-band.
                    yield _sse({"type": "error", "batch_index": index, **_llm_error_body(error)})
                    return
                yield _sse({"type": "batch_completed", "batch_index": index, "total_batches": total,
                            "markers": [asdict(marker) for marker in markers]})
            await run_in_threadpool(finish_fill, session, target)
            yield _sse({"type": "done", "status": target.status, "iteration_count": target.iteration_count})

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.post("/api/sessions/{session_id}/targets/{doc_id}/markers/{marker_id}/regenerate")
    def regenerate_marker(session_id: str, doc_id: str, marker_id: str) -> JsonBody:
        session = get_session(session_id)
        target = _find_target(session, doc_id)
        index = _marker_index(target, marker_id)
        if not run_batch(session, target, _plan_fill(session, target, [marker_id]), [marker_id]):
            raise HTTPException(status_code=502, detail="Provider returned no replacement")
        if target.status != "in_validation":  # to_fill, or validated with a now stale export
            target.status = "in_validation"
            store.save(session)
        return asdict(target.markers[index])

    @app.post("/api/sessions/{session_id}/targets/{doc_id}/validate")
    def validate_target(session_id: str, doc_id: str) -> JsonBody:
        session = get_session(session_id)
        target = _find_target(session, doc_id)
        if target.status != "in_validation":
            raise HTTPException(status_code=409, detail="Target must be filled before validation")
        output = _settings(session).output_dir / f"completed_{target.filename}"
        _render_output(session, target, output)
        target.status = "validated"
        target.output_path = str(output)
        store.save(session)
        return {"status": target.status,
                "download_url": f"/api/sessions/{session_id}/targets/{doc_id}/download"}

    @app.post("/api/sessions/{session_id}/targets/{doc_id}/reopen")
    def reopen_target(session_id: str, doc_id: str) -> dict[str, str]:
        session = get_session(session_id)
        target = _find_target(session, doc_id)
        target.status = "in_validation"
        store.save(session)
        return {"status": target.status}

    @app.get("/api/sessions/{session_id}/targets/{doc_id}/download")
    def download_validated(session_id: str, doc_id: str) -> FileResponse:
        target = _find_target(get_session(session_id), doc_id)
        if target.status != "validated" or not Path(target.output_path).is_file():
            raise HTTPException(status_code=403, detail="Document is not validated")
        return FileResponse(target.output_path, filename=f"completed_{target.filename}")

    @app.get("/api/sessions/{session_id}/targets/{doc_id}/preview")
    def preview_target(session_id: str, doc_id: str) -> JsonBody:
        """Render the document as it would be downloaded, with the current proposals applied.

        DOCX -> {"format": "html", "html"}; PDF -> {"format": "images", "pages": [data URIs]}.
        """
        session = get_session(session_id)
        target = _find_target(session, doc_id)
        if target.status == "validated" and Path(target.output_path).is_file():
            rendered = Path(target.output_path)
        else:
            rendered = _settings(session).output_dir / f"preview_{target.filename}"
            _render_output(session, target, rendered)
        return {"filename": target.filename, "status": target.status, **render_preview(rendered)}

    @app.get("/api/sessions/{session_id}/targets/{doc_id}/tagged-template")
    def download_tagged_template(session_id: str, doc_id: str) -> FileResponse:
        """Re-export the source with every marker written back as a <here> tag (reusable template)."""
        session = get_session(session_id)
        target = _find_target(session, doc_id)
        output = _settings(session).output_dir / f"tagged_{target.filename}"
        export_tagged_template_document(Path(target.source_path), output, target.markers)
        return FileResponse(output, filename=output.name)

    return app


app = create_app()
