"""Phase 4: TF-IDF keyword search, sentence-embedding semantic search, cosine similarity (Top-K via Min-Heap)."""
import hashlib
import math
import re
from bisect import bisect_left
from collections import defaultdict
from html import escape
from pathlib import Path

import numpy as np

import database
from config import DATA_DIR
from core.document_processor import tokenize
from core.inverted_index import InvertedIndex, build_trie, query_terms
from core.min_heap import top_k
from core.trie import Trie

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
EMBEDDINGS_DIR = DATA_DIR / "embeddings"

MIN_SEMANTIC = 0.2          # cosine similarity below this is treated as "not related"
MODES = ("keyword", "semantic")
DEFINITION_BOOST = 0.5      # for "what is X?" questions: final = 0.5 * score + 0.5 if the passage defines X

_INTENT = re.compile(r"^\s*(?:what\s+(?:is|are|was|were)|what's|define|definition\s+of|meaning\s+of)\s+"
                     r"(?:(?:a|an|the)\s+)?(.+?)\s*[?.!]*\s*$", re.I)


def definition_regex(query):
    """For 'what is X?' style questions, a regex matching sentences that define X ('X is a ...'). Else None."""
    match = _INTENT.match(query)
    words = tokenize(match.group(1)) if match else []
    if not 1 <= len(words) <= 5:
        return None
    subject = r"\s+".join(re.escape(w) for w in words)
    return re.compile(rf"\b{subject}s?\s+(?:is|are)\s+(?:a|an|the|defined|called|known)\b"
                      rf"|\b{subject}s?\s+(?:means|refers\s+to|stands\s+for|can\s+be\s+defined)\b"
                      rf"|\bdefinition\s+of\s+(?:a\s+|an\s+|the\s+)?{subject}\b", re.I)


class SearchError(Exception):
    """A user-friendly search problem."""


class EmbeddingError(SearchError):
    pass


# ---------- sentence-transformer model (loaded once per process) ----------

_model = None


def load_model():
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer
        _model = SentenceTransformer(MODEL_NAME)
    return _model


def default_embedder(texts):
    return load_model().encode(list(texts), batch_size=32, normalize_embeddings=True, show_progress_bar=False)


# ---------- helpers ----------

_WORD = re.compile(r"([A-Za-z0-9]+(?:'[A-Za-z]+)?)")


def highlight_html(text, terms):
    """HTML-escape text and wrap words that match the query terms in <mark>."""
    termset = set(terms)
    parts = _WORD.split(text)           # odd positions are words
    return "".join(
        f"<mark>{escape(p)}</mark>" if i % 2 and p.lower() in termset else escape(p)
        for i, p in enumerate(parts)
    )


def _bare(word):
    return re.sub(r"^[^A-Za-z0-9]+|[^A-Za-z0-9]+$", "", word).lower()


def make_snippet(text, terms, max_words, definition=None):
    """Shorten a passage to about max_words words (0 = keep it whole).

    The window starts at the sentence that defines the subject when there is one, otherwise where the most
    query words are close together, so the part you searched for stays visible.
    """
    words = text.split()
    if not max_words or len(words) <= max_words:
        return text
    match = definition.search(text) if definition else None
    start = 0
    if match:
        start = max(0, len(text[:match.start()].split()) - 1)          # include a leading "A"/"The"
    else:
        termset = set(terms)
        hits = [i for i, w in enumerate(words) if _bare(w) in termset]
        if hits:
            best = max(hits, key=lambda h: (bisect_left(hits, h + max_words) - bisect_left(hits, h), -h))
            start = max(0, best - 3)
    start = min(start, len(words) - max_words)
    end = start + max_words
    return ("… " if start else "") + " ".join(words[start:end]) + (" …" if end < len(words) else "")


def _normalize_rows(matrix):
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.where(norms == 0, 1, norms)


class SearchEngine:
    def __init__(self, embedder=None, embeddings_dir=EMBEDDINGS_DIR, model_name=MODEL_NAME):
        self.embedder = embedder or default_embedder
        self.embeddings_dir = Path(embeddings_dir)
        self.model_name = model_name
        self.embedding_error = None      # last embedding failure (keyword search still works)
        self._reset()

    def _reset(self):
        self.index, self.trie = InvertedIndex(), Trie()
        self.passages = {}               # passage_id -> row info
        self.vectors = {}                # passage_id -> unit vector
        self._matrix, self._matrix_ids = None, []

    # ----- loading and updating -----
    def sync(self):
        """Rebuild everything from SQLite; reuse saved embeddings and only embed what is missing."""
        self._reset()
        rows = database.get_passages_for_search()
        for row in rows:
            self._register(row)
        for doc_id in {r["document_id"] for r in rows}:
            self._load_cached_vectors(doc_id)
        self.trie = build_trie(self.index)
        self._embed_missing_quietly()

    def add_document(self, document_id):
        """Index a newly stored document and generate its embeddings once (not on every search)."""
        rows = database.get_passages_for_search(document_id)
        for row in rows:
            self._register(row)
        self.trie = build_trie(self.index)
        self._embed_missing_quietly()
        return len(rows)

    def remove_document(self, document_id):
        """Remove a document's passages, index entries, embeddings (memory + file) and Trie words."""
        pids = list(self.index.doc_passages.get(document_id, ()))
        self.index.remove_document(document_id)
        for pid in pids:
            self.passages.pop(pid, None)
            self.vectors.pop(pid, None)
        self._matrix = None
        self._embedding_path(document_id).unlink(missing_ok=True)
        self.trie = build_trie(self.index)
        return len(pids)

    def document_status(self, document_id):
        """'ready' when every passage has an embedding, otherwise 'pending' (keyword search still works)."""
        pids = self.index.doc_passages.get(document_id, ())
        return "ready" if pids and all(p in self.vectors for p in pids) else "pending"

    def retry_embeddings(self):
        self._embed_missing_quietly()

    def _register(self, row):
        self.passages[row["id"]] = dict(row)
        self.index.add_passage(row["id"], row["document_id"], row["text"])

    # ----- embeddings -----
    def _embed(self, texts):
        try:
            vectors = np.asarray(self.embedder(texts), dtype=np.float32)
        except Exception as err:
            raise EmbeddingError(f"The embedding model could not run: {err}") from err
        if vectors.ndim != 2 or len(vectors) != len(texts):
            raise EmbeddingError("The embedding model returned an unexpected result.")
        return _normalize_rows(vectors)

    def _embed_missing_quietly(self):
        try:
            self.ensure_embeddings()
            self.embedding_error = None
        except EmbeddingError as err:
            self.embedding_error = str(err)

    def ensure_embeddings(self):
        missing = [pid for pid in self.passages if pid not in self.vectors]
        if not missing:
            return
        vectors = self._embed([self.passages[pid]["text"] for pid in missing])
        for pid, vec in zip(missing, vectors):
            self.vectors[pid] = vec
        self._matrix = None
        for doc_id in {self.passages[pid]["document_id"] for pid in missing}:
            self._save_vectors(doc_id)

    def _embedding_path(self, document_id):
        return self.embeddings_dir / f"doc_{document_id}.npz"

    def _doc_pids(self, document_id):
        return sorted(self.index.doc_passages.get(document_id, ()))

    def _texts_hash(self, pids):
        return hashlib.sha256("\n".join(self.passages[p]["text"] for p in pids).encode("utf-8")).hexdigest()

    def _save_vectors(self, document_id):
        pids = self._doc_pids(document_id)
        if not pids or any(p not in self.vectors for p in pids):
            return
        self.embeddings_dir.mkdir(parents=True, exist_ok=True)
        np.savez(self._embedding_path(document_id), ids=np.array(pids), vectors=np.stack([self.vectors[p] for p in pids]),
                 model=self.model_name, texts_hash=self._texts_hash(pids))

    def _load_cached_vectors(self, document_id):
        path, pids = self._embedding_path(document_id), self._doc_pids(document_id)
        if not path.exists() or not pids:
            return
        try:
            with np.load(path) as saved:
                valid = (str(saved["model"]) == self.model_name and list(saved["ids"]) == pids
                         and str(saved["texts_hash"]) == self._texts_hash(pids))
                if valid:
                    for pid, vec in zip(pids, saved["vectors"]):
                        self.vectors[pid] = vec
        except Exception:
            pass                                  # unreadable cache: it will simply be regenerated

    def _matrix_for_search(self):
        if self._matrix is None:
            self._matrix_ids = list(self.vectors)
            self._matrix = np.stack([self.vectors[p] for p in self._matrix_ids]) if self._matrix_ids else np.empty((0, 0))
        return self._matrix, self._matrix_ids

    # ----- scoring -----
    def _tfidf_scores(self, terms):
        """score(passage) = sum over terms of TF * IDF, TF = count / passage length, IDF = ln((N+1)/(df+1)) + 1."""
        n = self.index.passage_count
        scores = defaultdict(float)
        for term in terms:
            postings = self.index.lookup(term)
            if not postings:
                continue
            idf = math.log((n + 1) / (len(postings) + 1)) + 1
            for pid, positions in postings.items():
                scores[pid] += (len(positions) / (self.index.passage_length[pid] or 1)) * idf
        return scores

    def _semantic_scores(self, query):
        """Cosine similarity between the query and every passage (vectors are unit length, so a dot product)."""
        self.ensure_embeddings()
        matrix, ids = self._matrix_for_search()
        if not ids:
            return {}
        sims = matrix @ self._embed([query])[0]
        return {pid: max(0.0, float(s)) for pid, s in zip(ids, sims)}

    # ----- searching -----
    def search(self, query, mode="semantic", k=5, course=None):
        """Top-k passages, best first: [{rank, score, tfidf, semantic, passage fields...}]."""
        mode = mode.lower()
        if mode not in MODES:
            raise SearchError(f"Unknown search mode '{mode}'.")
        if not query.strip():
            return []
        allowed = lambda pid: not course or self.passages[pid]["course"] == course

        if mode == "keyword":
            tfidf = {p: s for p, s in self._tfidf_scores(query_terms(query)).items() if allowed(p)}
            top_tfidf = max(tfidf.values(), default=0.0)
            tfidf = {p: s / top_tfidf for p, s in tfidf.items()} if top_tfidf else {}   # scale to 0..1
            scores, semantic = dict(tfidf), {}
        else:
            tfidf = {}
            semantic = {p: s for p, s in self._semantic_scores(query).items() if allowed(p)}
            scores = {p: s for p, s in semantic.items() if s >= MIN_SEMANTIC}

        definition, definitions, scored = definition_regex(query), set(), []
        for pid, score in scores.items():
            if definition:                                   # "what is X?" -> prefer passages that define X
                is_def = bool(definition.search(self.passages[pid]["text"]))
                score = (1 - DEFINITION_BOOST) * score + DEFINITION_BOOST * is_def
                if is_def:
                    definitions.add(pid)
            scored.append((score, pid))
        best = top_k(scored, k)                                   # Min-Heap Top-K

        return [self._result(rank, score, pid, tfidf.get(pid, 0.0), semantic.get(pid, 0.0), pid in definitions)
                for rank, (score, pid) in enumerate(best, start=1)]

    def _result(self, rank, score, pid, tfidf, semantic, definition=False):
        info = self.passages[pid]
        return {"rank": rank, "score": score, "tfidf": tfidf, "semantic": semantic, "definition": definition, "passage_id": pid,
                "document_id": info["document_id"], "filename": info["filename"], "course": info["course"],
                "location_type": info["location_type"], "location_number": info["location_number"],
                "text": info["text"]}

    def suggest(self, text, limit=8):
        """Autocomplete the last word being typed."""
        words = re.findall(r"[A-Za-z0-9']+", text)
        return self.trie.autocomplete(words[-1], limit) if words and not text.endswith(" ") else []
