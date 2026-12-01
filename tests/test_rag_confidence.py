from dataclasses import replace
from pathlib import Path
import unittest

from docuwriter.config import Settings
from docuwriter.models import ContextChunk, Placeholder
from docuwriter.retriever import BM25ContextRetriever

CHUNKS = [
    ContextChunk("specs.docx", 0, "Observability: metrics are scraped by Prometheus, logs shipped to OpenSearch, "
                                  "traces collected with OpenTelemetry."),
    ContextChunk("security.docx", 0, "Secrets are rotated every 30 days. API authentication uses JWT."),
    ContextChunk("specs.docx", 1, "The platform runs on Kubernetes in a private network."),
]


def _zone(section: str, hint: str) -> Placeholder:
    return Placeholder("p", section, hint, f"<here>{hint}</here>", "paragraph")


class RagConfidenceTests(unittest.TestCase):
    def test_well_covered_zone_scores_higher_than_uncovered_zone(self) -> None:
        retriever = BM25ContextRetriever(CHUNKS)
        covered, chunk = retriever.confidence(_zone("DAT > Observability",
                                                    "Describe how metrics, logs and traces are collected."))
        uncovered, none = retriever.confidence(_zone("DAT > Disaster recovery",
                                                     "State the RTO and RPO targets."))
        self.assertGreater(covered, uncovered)
        assert chunk is not None
        self.assertEqual((chunk.source_file, chunk.chunk_index), ("specs.docx", 0))
        self.assertEqual(uncovered, 0.0)
        self.assertIsNone(none)

    def test_only_deepest_section_title_counts(self) -> None:
        # "platform" in the document title must not inflate every zone's score.
        retriever = BM25ContextRetriever(CHUNKS)
        score, _ = retriever.confidence(_zone("1 Cloud Platform / 1.1 Disaster recovery", "RTO targets"))
        self.assertEqual(score, 0.0)

    def test_empty_context_or_query(self) -> None:
        self.assertEqual(BM25ContextRetriever([]).confidence(_zone("A", "anything")), (0.0, None))
        self.assertEqual(BM25ContextRetriever(CHUNKS).confidence(_zone("", "Describe the")), (0.0, None))

    def test_settings_bucket_scores(self) -> None:
        settings = replace(Settings.from_env(Path.cwd()), rag_high_threshold=1.0, rag_low_threshold=0.3)
        self.assertEqual(settings.rag_confidence(1.2), "high")
        self.assertEqual(settings.rag_confidence(0.5), "moderate")
        self.assertEqual(settings.rag_confidence(0.1), "low")


if __name__ == "__main__":
    unittest.main()
