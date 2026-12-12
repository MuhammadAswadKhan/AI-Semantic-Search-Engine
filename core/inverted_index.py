"""Hash-map (dict) Inverted Index: word -> {passage_id: [positions]}."""
from core.document_processor import tokenize
from core.trie import Trie

STOPWORDS = frozenset("""a an and are as at be been by do does for from has have how i in is it its of on or
that the their there these this to was were what when where which who why will with you your can into than then
them they about after also but not so such if""".split())


def content_terms(tokens):
    """(position, term) pairs for useful words; positions refer to the full token list."""
    return [(pos, t) for pos, t in enumerate(tokens) if len(t) > 1 and t not in STOPWORDS]


def query_terms(text):
    """Unique searchable words of a query, in order. Uses the same rules as indexing."""
    seen = {}
    for _, term in content_terms(tokenize(text)):
        seen.setdefault(term, None)
    return list(seen)


class InvertedIndex:
    def __init__(self):
        self.index = {}             # word -> {passage_id: [positions]}
        self.passage_doc = {}       # passage_id -> document_id
        self.passage_terms = {}     # passage_id -> set of words (makes removal fast)
        self.passage_length = {}    # passage_id -> number of indexed words (used by TF-IDF)
        self.doc_passages = {}      # document_id -> set of passage_ids

    # ----- updating -----
    def add_passage(self, passage_id, document_id, text):
        if passage_id in self.passage_doc:
            self.remove_passage(passage_id)
        pairs = content_terms(tokenize(text))
        for pos, term in pairs:
            self.index.setdefault(term, {}).setdefault(passage_id, []).append(pos)
        self.passage_doc[passage_id] = document_id
        self.passage_terms[passage_id] = {t for _, t in pairs}
        self.passage_length[passage_id] = len(pairs)
        self.doc_passages.setdefault(document_id, set()).add(passage_id)

    def remove_passage(self, passage_id):
        document_id = self.passage_doc.pop(passage_id, None)
        if document_id is None:
            return
        for term in self.passage_terms.pop(passage_id):
            postings = self.index[term]
            del postings[passage_id]
            if not postings:
                del self.index[term]           # word no longer appears anywhere
        self.passage_length.pop(passage_id, None)
        self.doc_passages[document_id].discard(passage_id)
        if not self.doc_passages[document_id]:
            del self.doc_passages[document_id]

    def remove_document(self, document_id):
        """Remove every entry that belongs to a document. Returns how many passages were removed."""
        passage_ids = list(self.doc_passages.get(document_id, ()))
        for pid in passage_ids:
            self.remove_passage(pid)
        return len(passage_ids)

    # ----- lookup -----
    def lookup(self, word):
        """{passage_id: [positions]} for a word (empty dict if unknown). O(1)."""
        return self.index.get(word.lower(), {})

    def documents_for(self, word):
        return sorted({self.passage_doc[pid] for pid in self.lookup(word)})

    def candidates(self, terms):
        """Passage ids containing at least one of the terms."""
        found = set()
        for term in terms:
            found.update(self.lookup(term))
        return found

    def document_frequency(self, word):
        """Number of passages containing the word (used for IDF)."""
        return len(self.lookup(word))

    @property
    def passage_count(self):
        return len(self.passage_doc)

    @property
    def vocabulary_size(self):
        return len(self.index)


def build_index(passage_rows):
    """Build an index from rows with id, document_id and text (e.g. database.get_passages())."""
    idx = InvertedIndex()
    for row in passage_rows:
        idx.add_passage(row["id"], row["document_id"], row["text"])
    return idx


def build_trie(index):
    """Trie of every indexed word, weighted by how many passages contain it."""
    trie = Trie()
    for word, postings in index.index.items():
        trie.insert(word, len(postings))
    return trie
