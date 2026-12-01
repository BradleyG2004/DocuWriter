from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from docx import Document
from fastapi.testclient import TestClient
import fitz

from docuwriter.llm_client import LLMError
from docuwriter.models import Placeholder, ReplacementPair
from docuwriter.web import create_app


class FakeProvider:
    def complete_batch(self, context_text: str, batch: list[Placeholder]) -> tuple[list[ReplacementPair], bool]:
        return [
            ReplacementPair(item.placeholder_id, item.section_path, item.location_type,
                            item.raw_tag, f"Generated for {item.original_hint}")
            for item in batch
        ], True


class WebApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._data = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._data.name)
        self.client = TestClient(create_app(self.data_dir))

    def tearDown(self) -> None:
        self._data.cleanup()

    def test_session_survives_server_restart(self) -> None:
        session = self.client.post("/api/sessions/demo").json()
        sid, target = session["session_id"], session["target_docs"][0]
        marker_id = target["markers"][0]["placeholder_id"]
        self.client.patch(f"/api/sessions/{sid}/targets/{target['doc_id']}/markers/{marker_id}",
                          json={"proposed_replacement": "Kept across restarts"})

        restarted = TestClient(create_app(self.data_dir))  # fresh process state, same data dir
        reloaded = restarted.get(f"/api/sessions/{sid}")

        self.assertEqual(reloaded.status_code, 200)
        body = reloaded.json()
        self.assertEqual(len(body["context_docs"]), len(session["context_docs"]))
        markers = body["target_docs"][0]["markers"]
        self.assertEqual(markers[0]["proposed_replacement"], "Kept across restarts")
        self.assertTrue((self.data_dir / "sessions" / sid / "tocomplete").is_dir())

    def test_demo_session_regenerate_edit_validate_download(self) -> None:
        session = self.client.post("/api/sessions/demo").json()
        self.assertGreaterEqual(len(session["context_docs"]), 2)
        target = session["target_docs"][0]
        self.assertGreaterEqual(len(target["markers"]), 3)
        sid, doc_id = session["session_id"], target["doc_id"]
        marker_id = target["markers"][0]["placeholder_id"]

        with patch("docuwriter.web.create_provider", return_value=FakeProvider()):
            regenerated = self.client.post(
                f"/api/sessions/{sid}/targets/{doc_id}/markers/{marker_id}/regenerate")
        self.assertEqual(regenerated.status_code, 200)
        self.assertTrue(regenerated.json()["proposed_replacement"].startswith("Generated for"))
        self.assertIn(regenerated.json()["rag_confidence"], {"high", "moderate", "low"})

        edited = self.client.patch(f"/api/sessions/{sid}/targets/{doc_id}/markers/{marker_id}",
                                   json={"proposed_replacement": "Manually edited text"})
        self.assertEqual(edited.json()["proposed_replacement"], "Manually edited text")
        self.assertIsNone(edited.json()["rag_confidence"])  # hand-written: no retrieval claim

        validated = self.client.post(f"/api/sessions/{sid}/targets/{doc_id}/validate")
        self.assertEqual(validated.status_code, 200)
        downloaded = self.client.get(validated.json()["download_url"])
        self.assertEqual(downloaded.status_code, 200)
        text = "\n".join(p.text for p in Document(BytesIO(downloaded.content)).paragraphs)
        self.assertIn("Manually edited text", text)

    def test_editing_a_validated_document_reopens_it(self) -> None:
        session = self.client.post("/api/sessions/demo").json()
        sid, target = session["session_id"], session["target_docs"][0]
        base = f"/api/sessions/{sid}/targets/{target['doc_id']}"
        marker_id = target["markers"][0]["placeholder_id"]
        self.client.patch(f"{base}/markers/{marker_id}", json={"proposed_replacement": "v1"})
        self.client.post(f"{base}/reopen")
        self.assertEqual(self.client.post(f"{base}/validate").status_code, 200)

        self.client.patch(f"{base}/markers/{marker_id}", json={"proposed_replacement": "v2"})

        reloaded = self.client.get(f"/api/sessions/{sid}").json()["target_docs"][0]
        self.assertEqual(reloaded["status"], "in_validation")
        self.assertEqual(self.client.get(f"{base}/download").status_code, 403)

    def test_fill_passes_review_comments_to_the_model(self) -> None:
        session = self.client.post("/api/sessions/demo").json()
        sid, target = session["session_id"], session["target_docs"][0]
        doc_id, marker_id = target["doc_id"], target["markers"][0]["placeholder_id"]
        self.client.patch(f"/api/sessions/{sid}/targets/{doc_id}/markers/{marker_id}",
                          json={"review_comment": "Mention Kubernetes"})
        with patch("docuwriter.web.create_provider", return_value=FakeProvider()):
            filled = self.client.post(f"/api/sessions/{sid}/targets/{doc_id}/fill",
                                      json={"only_commented": True}).json()
        self.assertEqual(len(filled["replacements"]), 1)
        self.assertIn("Mention Kubernetes", filled["replacements"][0]["proposed_replacement"])
        self.assertEqual(filled["markers"][0]["review_comments"], [])  # applied feedback is resolved

    def test_pdf_target_with_user_drawn_marker(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            pdf_path = Path(directory) / "plain.pdf"
            document = fitz.open()
            document.new_page().insert_text((50, 50), "PDF without tags", fontsize=11)
            document.save(pdf_path)
            document.close()
            sid = self.client.post("/api/sessions").json()["session_id"]
            with pdf_path.open("rb") as handle:
                session = self.client.post(
                    f"/api/sessions/{sid}/target-files",
                    files=[("files", ("plain.pdf", handle, "application/pdf"))],
                ).json()
        doc_id = session["target_docs"][0]["doc_id"]
        marker = self.client.post(
            f"/api/sessions/{sid}/targets/{doc_id}/markers",
            json={"page_number": 1, "bbox": [40, 35, 180, 60], "location_type": "pdf",
                  "mode": "replace", "user_instruction": "Add a description"},
        ).json()
        with patch("docuwriter.web.create_provider", return_value=FakeProvider()):
            self.client.post(
                f"/api/sessions/{sid}/targets/{doc_id}/markers/{marker['placeholder_id']}/regenerate")
        self.client.patch(f"/api/sessions/{sid}/targets/{doc_id}/markers/{marker['placeholder_id']}",
                          json={"proposed_replacement": "PDF content added"})
        validated = self.client.post(f"/api/sessions/{sid}/targets/{doc_id}/validate")
        self.assertEqual(validated.status_code, 200)
        downloaded = self.client.get(validated.json()["download_url"])
        result = fitz.open(stream=downloaded.content, filetype="pdf")
        self.assertIn("PDF content added", result[0].get_text())
        result.close()

    def test_fill_stream_emits_one_event_per_batch_with_rag_confidence(self) -> None:
        session = self.client.post("/api/sessions/demo").json()
        sid, target = session["session_id"], session["target_docs"][0]
        with patch("docuwriter.web.create_provider", return_value=FakeProvider()):
            stream = self.client.post(f"/api/sessions/{sid}/targets/{target['doc_id']}/fill-stream")
        events = [json.loads(line[len("data: "):]) for line in stream.text.splitlines()
                  if line.startswith("data: ")]
        kinds = [event["type"] for event in events]
        self.assertEqual(kinds[0], "started")
        self.assertEqual(kinds[-1], "done")
        completed = [event for event in events if event["type"] == "batch_completed"]
        self.assertEqual(len(completed), events[0]["total_batches"])
        self.assertGreater(len(completed), 1)  # 9 demo zones, batch size 5
        markers = [marker for event in completed for marker in event["markers"]]
        self.assertEqual(len(markers), len(target["markers"]))
        self.assertTrue(all(m["rag_confidence"] in {"high", "moderate", "low"} for m in markers))
        self.assertTrue(all(isinstance(m["rag_score"], float) for m in markers))
        reloaded = self.client.get(f"/api/sessions/{sid}").json()["target_docs"][0]
        self.assertEqual(reloaded["status"], "in_validation")

    def test_zones_skipped_by_the_model_are_requested_again(self) -> None:
        class ForgetfulProvider(FakeProvider):
            calls: list[int] = []

            def complete_batch(self, context_text: str, batch: list[Placeholder]) -> tuple[list[ReplacementPair], bool]:
                self.calls.append(len(batch))
                pairs, ok = super().complete_batch(context_text, batch)
                return (pairs[1:] if len(self.calls) == 1 else pairs), ok  # drops one zone the first time

        session = self.client.post("/api/sessions/demo").json()
        sid, target = session["session_id"], session["target_docs"][0]
        first_batch = 5
        provider = ForgetfulProvider()
        with patch("docuwriter.web.create_provider", return_value=provider):
            filled = self.client.post(f"/api/sessions/{sid}/targets/{target['doc_id']}/fill").json()
        self.assertEqual(provider.calls[:2], [first_batch, 1])
        self.assertTrue(all(marker["proposed_replacement"] for marker in filled["markers"]))
        self.assertEqual(len(filled["markers"]), len(target["markers"]))

    def test_batches_never_split_a_table_row(self) -> None:
        session = self.client.post("/api/templates/purchase-order/sessions").json()
        sid, target = session["session_id"], session["target_docs"][0]
        with patch("docuwriter.web.create_provider", return_value=FakeProvider()):
            stream = self.client.post(f"/api/sessions/{sid}/targets/{target['doc_id']}/fill-stream")
        started = json.loads(stream.text.split("\n\n")[0][len("data: "):])
        coords = {m["placeholder_id"]: m["table_coords"] for m in target["markers"]}
        row_of_batch: dict[tuple[int, int], set[int]] = {}
        for index, batch in enumerate(started["batches"]):
            self.assertLessEqual(len(batch), 5)
            for marker_id in batch:
                if coords[marker_id]:
                    row_of_batch.setdefault(tuple(coords[marker_id][:2]), set()).add(index)
        self.assertEqual(len(row_of_batch), 4)  # four item rows
        self.assertTrue(all(len(batches) == 1 for batches in row_of_batch.values()))

    def test_llm_failure_returns_502_and_stream_error_event(self) -> None:
        class DownProvider:
            def complete_batch(self, context_text: str, batch: list[Placeholder]) -> tuple[list[ReplacementPair], bool]:
                raise LLMError("Ollama is unreachable at http://localhost:11434. Is it running?",
                               ConnectionError("refused"), provider="ollama")

        session = self.client.post("/api/sessions/demo").json()
        sid, doc_id = session["session_id"], session["target_docs"][0]["doc_id"]
        with patch("docuwriter.web.create_provider", return_value=DownProvider()):
            response = self.client.post(f"/api/sessions/{sid}/targets/{doc_id}/fill")
            stream = self.client.post(f"/api/sessions/{sid}/targets/{doc_id}/fill-stream")
        self.assertEqual(response.status_code, 502)
        body = response.json()
        self.assertEqual(body["error"], "llm_unavailable")
        self.assertTrue(body["retryable"])
        self.assertIn("unreachable", body["message"])
        self.assertIn('"type": "error"', stream.text)
        self.assertIn("llm_unavailable", stream.text)

    def test_template_library_lists_and_starts_sessions(self) -> None:
        templates = self.client.get("/api/templates").json()
        ids = {item["id"] for item in templates}
        self.assertTrue({"dat-cloud", "service-agreement", "product-spec"} <= ids)
        session = self.client.post("/api/templates/service-agreement/sessions").json()
        self.assertEqual(session["target_docs"][0]["filename"], "service-agreement.docx")
        self.assertGreaterEqual(len(session["target_docs"][0]["markers"]), 7)
        self.assertEqual([doc["filename"] for doc in session["context_docs"]], ["commercial_proposal.docx"])
        self.assertEqual(self.client.post("/api/templates/..%2Fschema/sessions").status_code, 404)

    def test_llm_config_never_leaks_api_key(self) -> None:
        with patch.dict("os.environ", {"LLM_PROVIDER": "openai", "OPENAI_API_KEY": "sk-secret",
                                       "OPENAI_MODEL": "gpt-4o-mini"}):
            body = self.client.get("/api/config/llm").json()
        self.assertEqual((body["provider"], body["model"]), ("openai", "gpt-4o-mini"))
        self.assertNotIn("sk-secret", json.dumps(body))

    def test_docx_preview_shows_current_proposals(self) -> None:
        session = self.client.post("/api/sessions/demo").json()
        sid, target = session["session_id"], session["target_docs"][0]
        marker_id = target["markers"][0]["placeholder_id"]
        self.client.patch(f"/api/sessions/{sid}/targets/{target['doc_id']}/markers/{marker_id}",
                          json={"proposed_replacement": "Previewed proposal"})
        preview = self.client.get(f"/api/sessions/{sid}/targets/{target['doc_id']}/preview").json()
        self.assertEqual(preview["format"], "html")
        self.assertIn("Previewed proposal", preview["html"])
        self.assertIn("<table", preview["html"])

    def test_pdf_preview_returns_page_images(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            pdf_path = Path(directory) / "two_pages.pdf"
            document = fitz.open()
            document.new_page().insert_text((50, 50), "Page one", fontsize=11)
            document.new_page().insert_text((50, 50), "Page two", fontsize=11)
            document.save(pdf_path)
            document.close()
            sid = self.client.post("/api/sessions").json()["session_id"]
            with pdf_path.open("rb") as handle:
                session = self.client.post(f"/api/sessions/{sid}/target-files",
                                           files=[("files", ("two_pages.pdf", handle, "application/pdf"))]).json()
        doc_id = session["target_docs"][0]["doc_id"]
        preview = self.client.get(f"/api/sessions/{sid}/targets/{doc_id}/preview").json()
        self.assertEqual(preview["format"], "images")
        self.assertEqual(preview["total_pages"], 2)
        self.assertTrue(preview["pages"][0].startswith("data:image/png;base64,"))

    def test_rejects_unsupported_upload_and_unknown_session(self) -> None:
        sid = self.client.post("/api/sessions").json()["session_id"]
        response = self.client.post(f"/api/sessions/{sid}/target-files",
                                    files=[("files", ("notes.txt", b"hello", "text/plain"))])
        self.assertEqual(response.status_code, 415)
        self.assertEqual(self.client.get("/api/sessions/does-not-exist").status_code, 404)
        self.assertEqual(self.client.get("/api/sessions/" + "0" * 32).status_code, 404)
        self.assertEqual(self.client.get("/api/sessions/..%2F..%2Fetc").status_code, 404)


if __name__ == "__main__":
    unittest.main()
