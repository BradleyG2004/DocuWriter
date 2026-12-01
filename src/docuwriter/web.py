"""FastAPI application: multi-document sessions for filling templates."""

from dataclasses import asdict, dataclass, field, replace
import json
from pathlib import Path
import tempfile
from typing import Any, AsyncIterator
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, UploadFile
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
    TargetDocumentState,
)
from .parser import load_context_chunks, serialize_document_for_reader
from .retriever import BM25ContextRetriever
from .writer import (
    apply_interactive_replacements_to_docx,
    apply_replacements_to_document,
    export_tagged_template_document,
)

SUPPORTED_SUFFIXES = {".docx", ".pdf"}
# JSON request bodies are free-form objects coming from the browser.
JsonBody = dict[str, Any]


@dataclass
class Session:
    session_id: str
    root: Path
    context_docs: list[ContextDocumentState] = field(default_factory=list)
    target_docs: list[TargetDocumentState] = field(default_factory=list)

    @property
    def settings(self) -> Settings:
        """Environment settings with directories pinned to this session's workspace."""
        return replace(
            Settings.from_env(self.root),
            root_dir=self.root,
            context_dir=self.root / "context",
            tocomplete_dir=self.root / "tocomplete",
            output_dir=self.root / "output",
        )


def _new_workspace(prefix: str) -> Path:
    root = Path(tempfile.mkdtemp(prefix=prefix))
    for name in ("context", "tocomplete", "output"):
        (root / name).mkdir(exist_ok=True)
    return root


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
    chunks = [chunk for chunk in load_context_chunks(path.parent, session.settings.chunk_size_chars)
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


def _apply_pairs(target: TargetDocumentState, pairs: list[ReplacementPair]) -> None:
    by_id = {pair.placeholder_id: pair for pair in pairs}
    target.markers = [
        replace(marker, proposed_replacement=by_id[marker.marker_id].proposed_replacement)
        if marker.marker_id in by_id else marker
        for marker in target.markers
    ]


def _render_output(session: Session, target: TargetDocumentState, output: Path) -> None:
    """Write ``output`` = source document with every proposed replacement applied."""
    source = Path(target.source_path)
    placeholders = [_placeholder(marker) for marker in target.markers]
    pairs = [ReplacementPair(marker.marker_id, marker.section_path, marker.location_type,
                             marker.raw_tag, marker.proposed_replacement)
             for marker in target.markers if marker.proposed_replacement]
    highlight = session.settings.highlight_replacements
    if source.suffix.lower() == ".docx":
        # Handles both <here> tags and user-drawn markers (selection, insert_after, table cells).
        apply_interactive_replacements_to_docx(source, output, placeholders, pairs, highlight)
    else:
        apply_replacements_to_document(source, output, placeholders, pairs, highlight)


def create_app() -> FastAPI:
    app = FastAPI(title="DocuWriter")
    sessions: dict[str, Session] = {}
    static_dir = Path(__file__).parent / "static"
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    @app.exception_handler(LLMError)
    async def llm_error_handler(_: Request, error: LLMError) -> JSONResponse:
        return JSONResponse(status_code=502, content=_llm_error_body(error))

    def get_session(session_id: str) -> Session:
        session = sessions.get(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Unknown session")
        return session

    def register(session: Session) -> Session:
        sessions[session.session_id] = session
        return session

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(static_dir / "index.html")

    @app.post("/api/sessions")
    def create_session() -> JsonBody:
        session = register(Session(uuid4().hex, _new_workspace("docuwriter-")))
        return _session_payload(session)

    @app.post("/api/sessions/demo")
    def create_demo_session() -> JsonBody:
        session = register(Session(uuid4().hex, _new_workspace("docuwriter-demo-")))
        template, context_files = build_demo_workspace(session.root)
        for path in context_files:
            _ingest_context(session, path)
        _ingest_target(session, template)
        return _session_payload(session)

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
        return _session_payload(session)

    @app.post("/api/sessions/{session_id}/target-files")
    async def upload_target_files(session_id: str, files: list[UploadFile]) -> JsonBody:
        session = get_session(session_id)
        for upload in files:
            suffix = _check_suffix(upload.filename or "")
            path = session.root / "tocomplete" / Path(upload.filename or f"target{suffix}").name
            path.write_bytes(await upload.read())
            _ingest_target(session, path)
        return _session_payload(session)

    @app.post("/api/sessions/{session_id}/targets/{doc_id}/markers")
    def add_marker(session_id: str, doc_id: str, payload: JsonBody) -> JsonBody:
        target = _find_target(get_session(session_id), doc_id)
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
        return asdict(marker)

    @app.patch("/api/sessions/{session_id}/targets/{doc_id}/markers/{marker_id}")
    def patch_marker(session_id: str, doc_id: str, marker_id: str, payload: JsonBody) -> JsonBody:
        target = _find_target(get_session(session_id), doc_id)
        index = _marker_index(target, marker_id)
        marker = target.markers[index]
        comments = marker.review_comments
        if payload.get("review_comment"):
            comments = [*comments, str(payload["review_comment"])]
        if payload.get("clear_comments"):
            comments = []
        target.markers[index] = replace(
            marker,
            user_instruction=str(payload.get("user_instruction", marker.user_instruction)),
            proposed_replacement=str(payload.get("proposed_replacement", marker.proposed_replacement)),
            color=str(payload.get("color", marker.color)),
            review_comments=comments,
        )
        return asdict(target.markers[index])

    @app.delete("/api/sessions/{session_id}/targets/{doc_id}/markers/{marker_id}")
    def delete_marker(session_id: str, doc_id: str, marker_id: str) -> dict[str, bool]:
        target = _find_target(get_session(session_id), doc_id)
        target.markers.pop(_marker_index(target, marker_id))
        return {"deleted": True}

    def fill(session: Session, target: TargetDocumentState, only_commented: bool = False) -> list[ReplacementPair]:
        context = "\n".join(item.preview_excerpt for item in session.context_docs)
        target.generated_context_summary = build_document_context_with_ai(target.blocks, context)
        placeholders = [_placeholder(marker, for_llm=True) for marker in target.markers
                        if not only_commented or marker.review_comments]
        settings = session.settings
        retriever = BM25ContextRetriever(load_context_chunks(settings.context_dir, settings.chunk_size_chars))
        pairs: list[ReplacementPair] = []
        if placeholders:
            pairs, _ = create_provider(settings).complete_batch(
                target.generated_context_summary + "\n" +
                retriever.retrieve_for_batch(placeholders, settings.max_context_chars),
                placeholders,
            )
        _apply_pairs(target, pairs)
        target.status = "in_validation"
        target.iteration_count += 1
        return pairs

    @app.post("/api/sessions/{session_id}/targets/{doc_id}/fill")
    def fill_target(session_id: str, doc_id: str, payload: JsonBody | None = None) -> JsonBody:
        session = get_session(session_id)
        target = _find_target(session, doc_id)
        pairs = fill(session, target, bool((payload or {}).get("only_commented")))
        return {"status": target.status, "iteration_count": target.iteration_count,
                "generated_context_summary": target.generated_context_summary,
                "replacements": [asdict(pair) for pair in pairs]}

    @app.post("/api/sessions/{session_id}/targets/{doc_id}/fill-stream")
    async def fill_target_stream(session_id: str, doc_id: str,
                                 payload: JsonBody | None = None) -> StreamingResponse:
        session = get_session(session_id)
        target = _find_target(session, doc_id)

        async def events() -> AsyncIterator[str]:
            yield _sse({"type": "started", "total_markers": len(target.markers)})
            try:
                pairs = fill(session, target, bool((payload or {}).get("only_commented")))
            except LLMError as error:
                # Headers (200) are already sent once streaming starts: report in-band.
                yield _sse({"type": "error", **_llm_error_body(error)})
                return
            yield _sse({"type": "batch_completed", "replacements": [asdict(p) for p in pairs]})
            yield _sse({"type": "done", "status": target.status, "iteration_count": target.iteration_count})

        return StreamingResponse(events(), media_type="text/event-stream")

    @app.post("/api/sessions/{session_id}/targets/{doc_id}/markers/{marker_id}/regenerate")
    def regenerate_marker(session_id: str, doc_id: str, marker_id: str) -> JsonBody:
        session = get_session(session_id)
        target = _find_target(session, doc_id)
        index = _marker_index(target, marker_id)
        placeholder = _placeholder(target.markers[index], for_llm=True)
        settings = session.settings
        retriever = BM25ContextRetriever(load_context_chunks(settings.context_dir, settings.chunk_size_chars))
        pairs, _ = create_provider(settings).complete_batch(
            retriever.retrieve_for_batch([placeholder], settings.max_context_chars), [placeholder]
        )
        if not pairs:
            raise HTTPException(status_code=502, detail="Provider returned no replacement")
        _apply_pairs(target, pairs)
        if target.status == "to_fill":
            target.status = "in_validation"
        return asdict(target.markers[index])

    @app.post("/api/sessions/{session_id}/targets/{doc_id}/validate")
    def validate_target(session_id: str, doc_id: str) -> JsonBody:
        session = get_session(session_id)
        target = _find_target(session, doc_id)
        if target.status != "in_validation":
            raise HTTPException(status_code=409, detail="Target must be filled before validation")
        output = session.settings.output_dir / f"completed_{target.filename}"
        _render_output(session, target, output)
        target.status = "validated"
        target.output_path = str(output)
        return {"status": target.status,
                "download_url": f"/api/sessions/{session_id}/targets/{doc_id}/download"}

    @app.post("/api/sessions/{session_id}/targets/{doc_id}/reopen")
    def reopen_target(session_id: str, doc_id: str) -> dict[str, str]:
        target = _find_target(get_session(session_id), doc_id)
        target.status = "in_validation"
        return {"status": target.status}

    @app.get("/api/sessions/{session_id}/targets/{doc_id}/download")
    def download_validated(session_id: str, doc_id: str) -> FileResponse:
        target = _find_target(get_session(session_id), doc_id)
        if target.status != "validated" or not Path(target.output_path).is_file():
            raise HTTPException(status_code=403, detail="Document is not validated")
        return FileResponse(target.output_path, filename=f"completed_{target.filename}")

    @app.get("/api/sessions/{session_id}/targets/{doc_id}/tagged-template")
    def download_tagged_template(session_id: str, doc_id: str) -> FileResponse:
        """Re-export the source with every marker written back as a <here> tag (reusable template)."""
        session = get_session(session_id)
        target = _find_target(session, doc_id)
        output = session.settings.output_dir / f"tagged_{target.filename}"
        export_tagged_template_document(Path(target.source_path), output, target.markers)
        return FileResponse(output, filename=output.name)

    return app


app = create_app()
