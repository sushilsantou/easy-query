"""Knowledge base: Markdown docs split into sections, searched with BM25.

A small business's FAQ is a few dozen sections, so plain keyword ranking is
fast, free (no embedding calls against the Gemini quota) and easy to explain.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

STOPWORDS = set(
    """a an and are as at be but by can could do does for from get got have how i
    if in is it its me my of on or our please so that the their them there this to
    us want was we what when where which who will with would you your yours hi hello
    hey tell know about any some there offer run instead also just really still currently anything like love
    d s t m ll ve re""".split()  # last line: contraction fragments (i'd, it's, don't, i'm, we'll)
)


# Visitors ask "how much" / "cost"; the docs say "price". Keys and values are post-stem forms.
SYNONYMS = {
    "much": "price", "cost": "price", "pricing": "price", "fee": "price", "rate": "price",
    "expensive": "price", "cheap": "price", "trainer": "training",
    "quit": "cancel", "pause": "freeze", "hold": "freeze", "kid": "child", "children": "child",
    "open": "hour", "close": "hour", "join": "sign", "location": "address", "located": "address",
}


def _stem(word: str) -> str:
    if word in SYNONYMS:
        return SYNONYMS[word]
    # Porter step 1a plus -ing/-ed: enough for "classes"->"class", "cancelling"->"cancel".
    if word.endswith("sses"):
        word = word[:-2]
    elif word.endswith("ies") and len(word) > 4:
        word = word[:-3] + "y"
    elif word.endswith("s") and not word.endswith(("ss", "us")) and len(word) > 3:
        word = word[:-1]
    for suffix in ("ing", "ed"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            word = word[: -len(suffix)]
            if len(word) >= 4 and word[-1] == word[-2] and word[-1] not in "aeiouls":
                word = word[:-1]  # running -> runn -> run
            elif word.endswith("ll") and len(word) > 5:
                word = word[:-1]  # cancelling -> cancell -> cancel
            break
    return SYNONYMS.get(word, word)


def tokenize(text: str, extra_stopwords: frozenset[str] = frozenset()) -> list[str]:
    words = (w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOPWORDS)
    return [t for t in map(_stem, words) if t not in extra_stopwords]


@dataclass(frozen=True)
class Chunk:
    doc: str        # document title, e.g. "Memberships & Pricing"
    heading: str    # section heading, e.g. "Student discount"
    text: str       # section body (Markdown)

    @property
    def label(self) -> str:
        return f"{self.doc} > {self.heading}" if self.heading else self.doc


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float
    coverage: float  # IDF-weighted share of the query's terms found in this chunk (0..1)


def load_chunks(knowledge_dir: Path) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(knowledge_dir.glob("*.md")):
        doc = path.stem.replace("-", " ").title()
        heading, body = "", []

        def flush() -> None:
            text = "\n".join(body).strip()
            if text:
                chunks.append(Chunk(doc, heading, text))

        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("# "):
                doc = line[2:].strip()
            elif line.startswith("## "):
                flush()
                heading, body = line[3:].strip(), []
            else:
                body.append(line)
        flush()
    return chunks


class KnowledgeBase:
    K1, B = 1.5, 0.3  # low B: a long FAQ section is not less relevant for being long

    def __init__(self, chunks: list[Chunk], extra_stopwords: list[str] | None = None):
        """extra_stopwords: words that are noise for this business, e.g. its own name, or "gym" for a gym."""
        self.chunks = chunks
        self._stop = frozenset(_stem(w) for w in (extra_stopwords or []))
        # Headings are indexed twice: they are the best summary of a section.
        self._docs = [self._tok(f"{c.doc} {c.heading} {c.heading} {c.text}") for c in chunks]
        self._heads = [set(self._tok(c.heading)) for c in chunks]
        self._tf = [Counter(d) for d in self._docs]
        self._avg_len = sum(map(len, self._docs)) / max(len(self._docs), 1)
        df: Counter = Counter()
        for d in self._docs:
            df.update(set(d))
        n = len(self._docs)
        self._idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    @classmethod
    def from_dir(cls, knowledge_dir: Path, extra_stopwords: list[str] | None = None) -> "KnowledgeBase":
        return cls(load_chunks(knowledge_dir), extra_stopwords)

    def _tok(self, text: str) -> list[str]:
        return tokenize(text, self._stop)

    def search(self, query: str, k: int = 4) -> list[Hit]:
        terms = set(self._tok(query))
        if not terms:
            return []
        # A word the docs never use ("dogs") is rare, so it weighs the most: a section that
        # matches only the common words of a question has not really answered it.
        max_idf = max(self._idf.values(), default=1.0)
        weight = {t: self._idf.get(t, max_idf) for t in terms}
        total = sum(weight.values())
        hits = []
        for chunk, doc, tf, head in zip(self.chunks, self._docs, self._tf, self._heads):
            score, matched = 0.0, 0.0
            for t in terms:
                f = tf.get(t, 0)
                if not f:
                    continue
                matched += weight[t]
                norm = f + self.K1 * (1 - self.B + self.B * len(doc) / self._avg_len)
                score += self._idf[t] * f * (self.K1 + 1) / norm
            if score > 0:
                # A section whose heading names what was asked is the likeliest answer: up to 2x.
                score *= 1 + sum(weight[t] for t in terms & head) / total
                hits.append(Hit(chunk, score, matched / total))
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:k]
