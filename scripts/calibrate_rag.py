"""Print the normalised RAG confidence score of every zone of the DAT Cloud demo.

Used to calibrate RAG_HIGH_THRESHOLD / RAG_LOW_THRESHOLD:

    docker compose run --rm dev python scripts/calibrate_rag.py
"""

from pathlib import Path
import re
import tempfile

from docuwriter.config import Settings
from docuwriter.demo import build_demo_workspace
from docuwriter.parser import load_context_chunks, parse_target_document
from docuwriter.retriever import BM25ContextRetriever


def main() -> None:
    settings = Settings.from_env(Path.cwd())
    with tempfile.TemporaryDirectory() as directory:
        template, _ = build_demo_workspace(Path(directory))
        retriever = BM25ContextRetriever(load_context_chunks(Path(directory) / "context", settings.chunk_size_chars))
        print(f"{'score':>6}  {'bucket':<9} {'best source':<32} zone")
        for placeholder in parse_target_document(template):
            score, chunk = retriever.confidence(placeholder)
            source = f"{chunk.source_file}#{chunk.chunk_index}" if chunk else "-"
            section = re.split(r"\s+[/>]\s+", placeholder.section_path)[-1]
            print(f"{score:6.2f}  {settings.rag_confidence(score):<9} {source:<32} "
                  f"{section}: {placeholder.original_hint[:50]}")
    print(f"\nthresholds: high >= {settings.rag_high_threshold}, low < {settings.rag_low_threshold}")


if __name__ == "__main__":
    main()
