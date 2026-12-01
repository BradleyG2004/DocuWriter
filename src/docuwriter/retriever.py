"""Small dependency-free BM25 retriever."""

from collections import Counter
import math
import re

from .models import ContextChunk, Placeholder


def _tokens(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


# Words that carry no retrieval signal in a zone description: function words and the
# instruction verbs template authors use ("Describe the...", "State the...").
_NON_CONTENT = frozenset("""
a an and are as at be by for from how in into is it its of on or the this that to was what when where which
who with your our their them they you we
describe state summarize summarise explain list provide give write fill complete add name enter specify detail
le la les un une des du de et en au aux pour par sur dans avec est sont ce cette ces qui que
décrire indiquer préciser compléter renseigner lister
""".split())


def _content_terms(text: str) -> list[str]:
    """Distinct meaningful query terms (no stop-words, instruction verbs or bare numbers)."""
    return sorted({term for term in _tokens(text) if term not in _NON_CONTENT and not term.isdigit()})


class BM25ContextRetriever:
    def __init__(self, chunks: list[ContextChunk], k1: float = 1.5, b: float = 0.75) -> None:
        self.chunks = chunks
        self.k1 = k1
        self.b = b
        self._terms = [_tokens(chunk.text) for chunk in chunks]
        self._frequencies = [Counter(terms) for terms in self._terms]
        self._average_length = sum(map(len, self._terms)) / len(self._terms) if chunks else 0
        self._document_frequency: Counter[str] = Counter()
        for terms in self._terms:
            self._document_frequency.update(set(terms))

    def _score(self, query: list[str], index: int) -> float:
        frequencies = self._frequencies[index]
        length = len(self._terms[index])
        score = 0.0
        for term in query:
            frequency = frequencies[term]
            if not frequency:
                continue
            df = self._document_frequency[term]
            idf = math.log(1 + (len(self.chunks) - df + 0.5) / (df + 0.5))
            denominator = frequency + self.k1 * (1 - self.b + self.b * length / (self._average_length or 1))
            score += idf * frequency * (self.k1 + 1) / denominator
        return score

    def confidence(self, placeholder: Placeholder) -> tuple[float, ContextChunk | None]:
        """Top BM25 score for one zone, normalised by the number of query terms.

        The query is the deepest section title plus the zone instruction. Dividing
        by the query length makes scores comparable between short and long zone
        descriptions; roughly, it is the average evidence per query term found in
        the single best context chunk. Returns the score and that chunk.
        """
        section = re.split(r"\s+[/>]\s+", placeholder.section_path)[-1]  # parser joins titles with " / "
        query = _content_terms(f"{section} {placeholder.original_hint}")
        if not query or not self.chunks:
            return 0.0, None
        best = max(range(len(self.chunks)), key=lambda index: self._score(query, index))
        raw = self._score(query, best)
        return raw / len(query), (self.chunks[best] if raw > 0 else None)

    def retrieve_for_batch(self, batch: list[Placeholder], max_chars: int) -> str:
        query = _tokens(" ".join(f"{p.section_path} {p.original_hint}" for p in batch))
        ranked = sorted(enumerate(self.chunks), key=lambda item: self._score(query, item[0]), reverse=True)
        selected: list[str] = []
        used = 0
        for _, chunk in ranked:
            page_suffix = f" | Page {chunk.page_number}" if chunk.page_number is not None else ""
            text = f"\n[{chunk.source_file}{page_suffix}:{chunk.chunk_index}] {chunk.text}"
            if used + len(text) > max_chars:
                continue
            selected.append(text)
            used += len(text) + 1
        return "\n".join(selected)
