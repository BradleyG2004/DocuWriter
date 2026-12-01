"""SQLite-backed session store.

Sessions are small (a few documents, a few dozen markers), so ``save`` rewrites a
whole session in one transaction instead of tracking fine-grained changes.
File paths are stored relative to the session root so the data directory can be
moved or bind-mounted elsewhere (host vs. container) without breaking sessions.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, fields
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3

from .models import ContextDocumentState, InteractiveMarker, Session, TargetDocumentState, utc_now

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
_MARKER_FIELDS = {item.name for item in fields(InteractiveMarker)}
# Stored in dedicated columns / the replacements table rather than marker_json.
_MARKER_EXTERNAL_FIELDS = {"placeholder_id", "section_path", "user_instruction", "proposed_replacement", "rag_score"}


def _relative(path: str, root: Path) -> str:
    if not path:
        return ""
    try:
        return Path(path).resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path


def _absolute(path: str, root: Path) -> str:
    if not path or Path(path).is_absolute():
        return path
    return str(root / path)


def _marker_json(marker: InteractiveMarker) -> str:
    data = {key: value for key, value in asdict(marker).items() if key not in _MARKER_EXTERNAL_FIELDS}
    return json.dumps(data, ensure_ascii=False)


def _marker_from_row(row: sqlite3.Row) -> InteractiveMarker:
    data = {key: value for key, value in json.loads(row["marker_json"]).items() if key in _MARKER_FIELDS}
    for key in ("bbox", "table_coords"):
        if data.get(key) is not None:
            data[key] = tuple(data[key])
    extra = {"rag_score": row["rag_score"]} if "rag_score" in _MARKER_FIELDS else {}
    return InteractiveMarker(
        placeholder_id=row["marker_id"], section_path=row["section_path"],
        user_instruction=row["user_instruction"],
        proposed_replacement=row["proposed_replacement"] or "", **data, **extra,
    )


class SessionStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        # One short-lived connection per operation: safe across FastAPI's worker threads.
        connection = sqlite3.connect(self.db_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def save(self, session: Session) -> None:
        session.updated_at = utc_now()
        root = session.root
        with self._connect() as db:
            db.execute(
                "INSERT INTO sessions (session_id, created_at, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(session_id) DO UPDATE SET updated_at = excluded.updated_at",
                (session.session_id, session.created_at, session.updated_at),
            )
            db.execute("DELETE FROM context_docs WHERE session_id = ?", (session.session_id,))
            db.execute("DELETE FROM target_docs WHERE session_id = ?", (session.session_id,))
            for position, doc in enumerate(session.context_docs):
                db.execute(
                    "INSERT INTO context_docs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (doc.doc_id, session.session_id, position, doc.filename, doc.file_type,
                     doc.chunk_count, doc.preview_excerpt, json.dumps(doc.blocks, ensure_ascii=False),
                     _relative(doc.source_path, root)),
                )
            for position, target in enumerate(session.target_docs):
                self._insert_target(db, session.session_id, position, target, root)

    def _insert_target(self, db: sqlite3.Connection, session_id: str, position: int,
                       target: TargetDocumentState, root: Path) -> None:
        db.execute(
            "INSERT INTO target_docs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (target.doc_id, session_id, position, target.filename, target.file_type, target.status,
             target.generated_context_summary, json.dumps(target.blocks, ensure_ascii=False),
             target.iteration_count, _relative(target.source_path, root), _relative(target.output_path, root)),
        )
        for marker_position, marker in enumerate(target.markers):
            db.execute(
                "INSERT INTO markers VALUES (?, ?, ?, ?, ?, ?)",
                (target.doc_id, marker.marker_id, marker_position, marker.section_path,
                 marker.user_instruction, _marker_json(marker)),
            )
            if marker.proposed_replacement:
                db.execute(
                    "INSERT INTO replacements VALUES (?, ?, ?, ?, ?)",
                    (target.doc_id, marker.marker_id, marker.proposed_replacement,
                     getattr(marker, "rag_score", None), utc_now()),
                )

    def load(self, session_id: str, root: Path) -> Session | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
            if row is None:
                return None
            session = Session(session_id, root, created_at=row["created_at"], updated_at=row["updated_at"])
            for doc in db.execute(
                "SELECT * FROM context_docs WHERE session_id = ? ORDER BY position", (session_id,)
            ):
                session.context_docs.append(ContextDocumentState(
                    doc["doc_id"], doc["filename"], doc["file_type"], doc["chunk_count"],
                    doc["preview_excerpt"], json.loads(doc["blocks_json"]), _absolute(doc["source_path"], root),
                ))
            for doc in db.execute(
                "SELECT * FROM target_docs WHERE session_id = ? ORDER BY position", (session_id,)
            ).fetchall():
                markers = [_marker_from_row(item) for item in db.execute(
                    "SELECT m.*, r.proposed_replacement, r.rag_score FROM markers m "
                    "LEFT JOIN replacements r ON r.doc_id = m.doc_id AND r.marker_id = m.marker_id "
                    "WHERE m.doc_id = ? ORDER BY m.position", (doc["doc_id"],),
                )]
                session.target_docs.append(TargetDocumentState(
                    doc["doc_id"], doc["filename"], doc["file_type"], doc["status"],
                    doc["generated_context_summary"], json.loads(doc["blocks_json"]), markers,
                    doc["iteration_count"], _absolute(doc["source_path"], root),
                    _absolute(doc["output_path"], root),
                ))
            return session

    def purge_older_than(self, days: int) -> list[str]:
        """Delete sessions untouched for ``days`` days; return their ids so files can be removed."""
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
        with self._connect() as db:
            ids = [row["session_id"] for row in db.execute(
                "SELECT session_id FROM sessions WHERE updated_at < ?", (cutoff,))]
            db.executemany("DELETE FROM sessions WHERE session_id = ?", [(item,) for item in ids])
        return ids
