from pathlib import Path
import sqlite3
import tempfile
import unittest

from docuwriter.models import ContextDocumentState, InteractiveMarker, Session, TargetDocumentState
from docuwriter.persistence import SessionStore


def _session(root: Path) -> Session:
    session = Session("s1", root)
    session.context_docs.append(ContextDocumentState(
        "c1", "specs.docx", "docx", 2, "excerpt", [{"text": "Specs"}], str(root / "context" / "specs.docx"),
    ))
    session.target_docs.append(TargetDocumentState(
        "t1", "dat.docx", "docx", "in_validation", "summary", [{"text": "Architecture"}],
        [
            InteractiveMarker("m1", "DAT > Architecture", "Describe it", "<here>Describe it</here>",
                              table_coords=(0, 1, 1), review_comments=["shorter"],
                              proposed_replacement="Containerised on AWS"),
            InteractiveMarker("m2", "", "PDF zone", location_type="pdf", page_number=2,
                              bbox=(1.0, 2.0, 3.0, 4.0)),
        ],
        iteration_count=1, source_path=str(root / "tocomplete" / "dat.docx"),
    ))
    return session


class SessionStoreTests(unittest.TestCase):
    def test_round_trip_survives_a_new_store_instance(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "sessions" / "s1"
            db_path = Path(directory) / "docuwriter.db"
            SessionStore(db_path).save(_session(root))

            loaded = SessionStore(db_path).load("s1", root)  # simulates a server restart

            assert loaded is not None
            self.assertEqual(loaded.context_docs[0].source_path, str(root / "context" / "specs.docx"))
            target = loaded.target_docs[0]
            self.assertEqual(target.status, "in_validation")
            self.assertEqual(target.blocks, [{"text": "Architecture"}])
            first, second = target.markers
            self.assertEqual(first.proposed_replacement, "Containerised on AWS")
            self.assertEqual(first.table_coords, (0, 1, 1))
            self.assertEqual(first.review_comments, ["shorter"])
            self.assertEqual(second.bbox, (1.0, 2.0, 3.0, 4.0))
            self.assertEqual(second.proposed_replacement, "")

    def test_save_replaces_deleted_markers(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "s1"
            store = SessionStore(Path(directory) / "docuwriter.db")
            session = _session(root)
            store.save(session)
            session.target_docs[0].markers.pop(0)
            store.save(session)
            loaded = store.load("s1", root)
            assert loaded is not None
            self.assertEqual([m.marker_id for m in loaded.target_docs[0].markers], ["m2"])

    def test_unknown_session_and_purge(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "docuwriter.db"
            store = SessionStore(db_path)
            self.assertIsNone(store.load("missing", Path(directory)))
            store.save(_session(Path(directory)))
            with sqlite3.connect(db_path) as db:
                db.execute("UPDATE sessions SET updated_at = '2000-01-01T00:00:00+00:00'")
            self.assertEqual(store.purge_older_than(30), ["s1"])
            self.assertIsNone(store.load("s1", Path(directory)))
            with sqlite3.connect(db_path) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM markers").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
