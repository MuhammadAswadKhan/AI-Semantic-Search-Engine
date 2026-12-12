import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import random

import database
from core import document_processor as dp
from core.inverted_index import InvertedIndex, build_index, build_trie, query_terms
from core.min_heap import MinHeap, top_k
from core.search_engine import EmbeddingError, definition_regex, make_snippet, SearchEngine, SearchError, highlight_html
from core.trie import Trie


def make_pdf(pages):
    import pymupdf
    doc = pymupdf.open()
    for text in pages:
        doc.new_page().insert_text((72, 72), text)
    return doc.tobytes()


def make_docx(paragraphs):
    from docx import Document
    doc = Document()
    for p in paragraphs:
        doc.add_paragraph(p)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def make_pptx(slides):
    from pptx import Presentation
    from pptx.util import Inches
    prs = Presentation()
    for text in slides:
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        slide.shapes.add_textbox(Inches(1), Inches(1), Inches(5), Inches(1)).text_frame.text = text
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


class ExtractionTests(unittest.TestCase):
    def test_pdf_keeps_real_page_numbers(self):
        passages = dp.process_file("a.pdf", make_pdf(["Alpha page one", "Beta page two", "Gamma page three"]))
        self.assertEqual([p["location_number"] for p in passages], [1, 2, 3])
        self.assertTrue(all(p["location_type"] == "page" for p in passages))

    def test_pdf_skips_blank_page_but_keeps_numbering(self):
        passages = dp.process_file("a.pdf", make_pdf(["First", "", "Third"]))
        self.assertEqual([p["location_number"] for p in passages], [1, 3])

    def test_pptx_keeps_slide_numbers(self):
        passages = dp.process_file("s.pptx", make_pptx(["Slide A", "Slide B"]))
        self.assertEqual([(p["location_type"], p["location_number"]) for p in passages],
                         [("slide", 1), ("slide", 2)])

    def test_docx_and_txt_have_no_location(self):
        for name, data in (("n.docx", make_docx(["RAM is volatile memory."])), ("n.txt", b"RAM is volatile.")):
            p = dp.process_file(name, data)[0]
            self.assertIsNone(p["location_type"])
            self.assertIsNone(p["location_number"])

    def test_empty_corrupted_unsupported(self):
        for name, data in (("e.txt", b""), ("b.pdf", b"not a pdf"), ("b.docx", b"junk"),
                           ("b.pptx", b"junk"), ("x.exe", b"abc"), ("w.txt", b"   \n\n  ")):
            with self.assertRaises(dp.ProcessingError, msg=name):
                dp.process_file(name, data)


class TextTests(unittest.TestCase):
    def test_clean_and_tokenize(self):
        self.assertEqual(dp.clean_text("  Hello   world\n\n\n\nnext-\nword "), "Hello world\n\nnextword")
        self.assertEqual(dp.tokenize("RAM is Volatile, isn't it? 8GB"), ["ram", "is", "volatile", "isn't", "it", "8gb"])

    def test_long_text_is_split_into_bounded_passages(self):
        text = " ".join(f"Sentence number {i} ends here." for i in range(200))
        passages = dp.split_into_passages(text, max_words=50)
        self.assertGreater(len(passages), 1)
        self.assertTrue(all(len(p.split()) <= 50 for p in passages))


class IngestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.upload_dir = Path(self.tmp.name) / "uploads"
        database.DB_PATH = Path(self.tmp.name) / "test.db"
        database.init_db()

    def tearDown(self):
        self.tmp.cleanup()

    def test_ingest_duplicate_and_persistence(self):
        data = make_pdf(["RAM is a volatile memory used for temporary data storage."])
        self.assertEqual(dp.ingest("Lecture 1.pdf", data, "Computer Org", self.upload_dir)["status"], "ok")
        self.assertEqual(dp.ingest("copy.pdf", data, "", self.upload_dir)["status"], "duplicate")
        docs = database.list_documents()
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0]["filename"], "Lecture 1.pdf")      # original name preserved
        self.assertTrue(Path(docs[0]["stored_path"]).exists())
        database.init_db()                                          # "restart": data is still there
        self.assertEqual(len(database.list_documents("Computer Org")), 1)

    def test_bad_files_are_reported_and_not_stored(self):
        for name, data in (("e.txt", b""), ("b.pdf", b"nope"), ("x.zip", b"z")):
            self.assertEqual(dp.ingest(name, data, "", self.upload_dir)["status"], "error")
        self.assertEqual(database.list_documents(), [])
        self.assertFalse(self.upload_dir.exists() and any(self.upload_dir.iterdir()))

    def test_delete_removes_passages_and_file(self):
        dp.ingest("n.txt", b"Some notes about stacks and queues.", "", self.upload_dir)
        doc = database.list_documents()[0]
        self.assertTrue(database.delete_document(doc["id"]))
        self.assertEqual(database.get_passages(), [])
        self.assertFalse(Path(doc["stored_path"]).exists())


class MinHeapTests(unittest.TestCase):
    def test_heap_pops_in_ascending_order(self):
        heap, values = MinHeap(), random.Random(1).sample(range(1000), 200)
        for v in values:
            heap.push(v, f"item{v}")
        popped = [heap.pop()[0] for _ in range(len(heap))]
        self.assertEqual(popped, sorted(values))

    def test_top_k_matches_sorting(self):
        rng = random.Random(7)
        pairs = [(rng.random(), i) for i in range(500)]
        expected = sorted(pairs, key=lambda p: -p[0])[:10]
        self.assertEqual(top_k(iter(pairs), 10), expected)

    def test_top_k_edge_cases(self):
        self.assertEqual(top_k([(0.5, "a"), (0.9, "b")], 5), [(0.9, "b"), (0.5, "a")])   # fewer than K
        self.assertEqual(top_k([], 3), [])
        self.assertEqual(top_k([(1, "a")], 0), [])
        self.assertEqual([i for _, i in top_k([(1, "first"), (1, "second"), (1, "third")], 2)], ["first", "second"])


class TrieTests(unittest.TestCase):
    def setUp(self):
        self.trie = Trie()
        for word, weight in (("memory", 5), ("memo", 1), ("member", 2), ("computer", 9), ("compute", 3)):
            self.trie.insert(word, weight)

    def test_prefix_search_ranked_by_weight(self):
        self.assertEqual(self.trie.autocomplete("mem"), ["memory", "member", "memo"])
        self.assertEqual(self.trie.autocomplete("COMP", limit=1), ["computer"])

    def test_no_match_and_empty_prefix(self):
        self.assertEqual(self.trie.autocomplete("xyz"), [])
        self.assertEqual(self.trie.autocomplete(""), [])

    def test_contains(self):
        self.assertIn("memo", self.trie)
        self.assertNotIn("mem", self.trie)          # a prefix, not a stored word


class InvertedIndexTests(unittest.TestCase):
    def setUp(self):
        self.idx = InvertedIndex()
        self.idx.add_passage(1, 10, "RAM is a volatile memory used for temporary data storage.")
        self.idx.add_passage(2, 10, "The computer reads data from memory.")
        self.idx.add_passage(3, 20, "Hard disks provide permanent storage.")

    def test_lookup_documents_and_positions(self):
        self.assertEqual(sorted(self.idx.lookup("memory")), [1, 2])
        self.assertEqual(self.idx.documents_for("storage"), [10, 20])
        self.assertEqual(self.idx.lookup("ram")[1], [0])
        self.assertEqual(self.idx.lookup("unknownword"), {})
        self.assertEqual(self.idx.lookup("the"), {})             # stopwords are not indexed

    def test_query_terms_and_candidates(self):
        terms = query_terms("How does a computer store data temporarily?")
        self.assertEqual(terms, ["computer", "store", "data", "temporarily"])
        self.assertEqual(self.idx.candidates(terms), {1, 2})

    def test_remove_document_cleans_everything(self):
        self.assertEqual(self.idx.remove_document(10), 2)
        self.assertEqual(self.idx.passage_count, 1)
        self.assertEqual(self.idx.lookup("memory"), {})
        self.assertNotIn("ram", self.idx.index)                  # empty entries are deleted
        self.assertEqual(self.idx.documents_for("storage"), [20])
        self.assertNotIn(10, self.idx.doc_passages)

    def test_add_after_remove_and_reindex(self):
        self.idx.remove_document(20)
        self.idx.add_passage(4, 30, "Cache memory is fast.")
        self.idx.add_passage(4, 30, "Cache is fast.")             # re-adding replaces old entries
        self.assertEqual(self.idx.lookup("memory").keys(), {1, 2})

    def test_build_from_database_and_trie(self):
        with tempfile.TemporaryDirectory() as tmp:
            database.DB_PATH = Path(tmp) / "t.db"
            database.init_db()
            dp.ingest("n.txt", b"Stacks and queues are linear data structures.", "", Path(tmp) / "up")
            idx = build_index(database.get_passages())
            trie = build_trie(idx)
            self.assertEqual(idx.documents_for("stacks"), [1])
            self.assertEqual(trie.autocomplete("que"), ["queues"])
            self.assertEqual(trie.autocomplete("zzz"), [])


import numpy as np

GROUPS = [{"ram", "memory", "volatile", "temporary", "temporarily", "store", "data", "information", "briefly", "holds"},
          {"disk", "disks", "drive", "drives", "permanent", "storage", "hard"},
          {"network", "packets", "routers", "protocol"}]


class FakeEmbedder:
    """Tiny concept-based embedder so tests do not need to download the real model."""
    def __init__(self):
        self.calls = 0

    def __call__(self, texts):
        self.calls += 1
        out = []
        for text in texts:
            toks = dp.tokenize(text)
            vec = [sum(t in g for t in toks) for g in GROUPS]
            vec.append(0.1 * sum(not any(t in g for g in GROUPS) for t in toks))
            out.append(vec)
        return np.array(out, dtype=float)


class SearchEngineTests(unittest.TestCase):
    NOTES = [("a.txt", "RAM holds information briefly while the machine runs.", "OS"),
             ("b.txt", "Hard disks drives give permanent storage for data.", "OS"),
             ("c.txt", "Routers forward packets across a network.", "Net")]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        database.DB_PATH = root / "t.db"
        database.init_db()
        self.emb_dir, self.embedder = root / "emb", FakeEmbedder()
        self.engine = SearchEngine(self.embedder, self.emb_dir, model_name="fake")
        self.ids = {}
        for name, text, course in self.NOTES:
            result = dp.ingest(name, text.encode(), course, root / "up")
            self.ids[name] = result["document_id"]
            self.engine.add_document(result["document_id"])

    def tearDown(self):
        self.tmp.cleanup()

    def names(self, results):
        return [r["filename"] for r in results]

    def test_keyword_tfidf(self):
        results = self.engine.search("permanent storage", "keyword")
        self.assertEqual(self.names(results), ["b.txt"])
        self.assertAlmostEqual(results[0]["score"], 1.0)
        self.assertEqual(self.engine.search("quantum", "keyword"), [])

    def test_semantic_finds_different_wording(self):
        query = "How does a computer store data temporarily?"
        self.assertNotIn("a.txt", self.names(self.engine.search(query, "keyword")))   # no shared words
        self.assertEqual(self.engine.search(query, "semantic")[0]["filename"], "a.txt")

    def test_results_sorted_ranked_and_limited(self):
        results = self.engine.search("temporary memory data storage", "semantic", k=2)
        self.assertLessEqual(len(results), 2)
        self.assertEqual([r["rank"] for r in results], list(range(1, len(results) + 1)))
        scores = [r["score"] for r in results]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_course_filter_and_location_fields(self):
        results = self.engine.search("network packets", "semantic", course="OS")
        self.assertNotIn("c.txt", self.names(results))
        top = self.engine.search("network packets", "keyword")[0]
        self.assertEqual((top["filename"], top["course"], top["location_number"]), ("c.txt", "Net", None))

    def test_embeddings_are_cached_on_disk(self):
        self.assertTrue((self.emb_dir / f"doc_{self.ids['a.txt']}.npz").exists())
        before = self.embedder.calls
        restarted = SearchEngine(self.embedder, self.emb_dir, model_name="fake")
        restarted.sync()
        self.assertEqual(self.embedder.calls, before)                  # nothing re-embedded after restart
        self.assertEqual(restarted.search("information briefly", "semantic")[0]["filename"], "a.txt")

    def test_changed_model_invalidates_cache(self):
        other = SearchEngine(self.embedder, self.emb_dir, model_name="other-model")
        before = self.embedder.calls
        other.sync()
        self.assertGreater(self.embedder.calls, before)

    def test_remove_document_removes_everything(self):
        doc_id = self.ids["b.txt"]
        self.engine.remove_document(doc_id)
        database.delete_document(doc_id)
        self.assertEqual(self.engine.search("permanent storage", "keyword"), [])
        self.assertNotIn("b.txt", self.names(self.engine.search("data", "semantic")))
        self.assertFalse((self.emb_dir / f"doc_{doc_id}.npz").exists())
        self.assertEqual(self.engine.suggest("perm"), [])
        self.assertEqual(len(self.engine.vectors), 2)

    def test_model_failure_does_not_break_keyword_search(self):
        def broken(texts):
            raise RuntimeError("no internet")
        engine = SearchEngine(broken, self.emb_dir / "x", model_name="broken")
        engine.sync()
        self.assertIsNotNone(engine.embedding_error)
        self.assertEqual(self.names(engine.search("routers", "keyword")), ["c.txt"])
        with self.assertRaises(EmbeddingError):
            engine.search("routers", "semantic")

    def test_bad_input(self):
        self.assertEqual(self.engine.search("   ", "semantic"), [])
        with self.assertRaises(SearchError):
            self.engine.search("ram", "magic")

    def test_suggest_and_highlight(self):
        self.assertEqual(self.engine.suggest("tell me about rou"), ["routers"])
        self.assertEqual(self.engine.suggest("routers "), [])
        html = highlight_html("RAM & <b>data</b>, amp storage", ["ram", "data", "amp"])
        self.assertEqual(html, "<mark>RAM</mark> &amp; &lt;b&gt;<mark>data</mark>&lt;/b&gt;, <mark>amp</mark> storage")


    def test_definition_question_ranks_the_definition_first(self):
        root = Path(self.tmp.name)
        for name, text in (("quiz.txt", "Which linked list is used in music players? linked list quiz linked list."),
                           ("def.txt", "A linked list is a linear data structure where each node points to the next node.")):
            self.engine.add_document(dp.ingest(name, text.encode(), "DSA", root / "up")["document_id"])
        plain = self.engine.search("linked list", "keyword")
        self.assertEqual(plain[0]["filename"], "quiz.txt")            # short, repetitive passage wins on TF-IDF alone
        self.assertFalse(any(r["definition"] for r in plain))
        asked = self.engine.search("what is a linked list?", "keyword")
        self.assertEqual((asked[0]["filename"], asked[0]["definition"]), ("def.txt", True))

    def test_definition_regex(self):
        rx = definition_regex("What is a linked list?")
        self.assertTrue(rx.search("A Linked List is a chain of nodes."))
        self.assertTrue(rx.search("Linked lists are a flexible structure."))
        self.assertIsNone(rx.search("Which linked list is used in a music player?"))
        self.assertIsNone(definition_regex("linked list"))
        self.assertIsNone(definition_regex("what is the difference between a stack and a queue and a heap and a tree"))

    def test_make_snippet(self):
        filler = " ".join(f"word{i}" for i in range(60))
        text = f"{filler} then a linked list is a chain of nodes. {filler}"
        count = lambda t: len(t.replace("…", "").split())
        self.assertEqual(make_snippet(text, ["linked"], 0), text)                      # 0 = whole passage
        self.assertEqual(make_snippet("short text here", ["text"], 30), "short text here")
        by_terms = make_snippet(text, ["chain"], 30)
        self.assertEqual(count(by_terms), 30)
        self.assertIn("chain", by_terms)
        self.assertTrue(by_terms.startswith("… ") and by_terms.endswith(" …"))
        by_definition = make_snippet(text, ["linked", "list"], 30, definition_regex("what is a linked list?"))
        self.assertIn("a linked list is a chain", by_definition)
        self.assertLessEqual(count(by_definition), 30)
        self.assertEqual(count(make_snippet(text, ["nothingmatches"], 50)), 50)       # no hit: start of passage

    def test_search_history(self):
        database.add_search("ram", "hybrid")
        database.add_search("disk", "keyword")
        self.assertEqual([h["query"] for h in database.get_search_history()], ["disk", "ram"])
        self.assertEqual(database.get_stats()["searches"], 2)
        database.clear_search_history()
        self.assertEqual(database.get_search_history(), [])
        self.assertEqual(database.get_stats()["searches"], 2)          # total survives clearing the history

    def test_courses_and_document_status(self):
        self.assertEqual(database.list_courses(), ["Net", "OS"])
        self.assertEqual(self.engine.document_status(self.ids["a.txt"]), "ready")
        broken = SearchEngine(lambda t: 1 / 0, self.emb_dir / "none", model_name="broken")
        broken.sync()
        self.assertEqual(broken.document_status(self.ids["a.txt"]), "pending")


class EndToEndTests(unittest.TestCase):
    """Phase 6: the whole workflow with all four formats, bad files, restart and deletion."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        database.DB_PATH = self.root / "app.db"
        database.init_db()
        self.embedder = FakeEmbedder()
        self.engine = SearchEngine(self.embedder, self.root / "emb", model_name="fake")

    def tearDown(self):
        self.tmp.cleanup()

    def upload(self, name, data, course=""):
        result = dp.ingest(name, data, course, self.root / "up")
        if result["status"] == "ok":
            self.engine.add_document(result["document_id"])
        return result

    def test_full_workflow(self):
        files = {
            "lecture.pdf": make_pdf(["Computers have many parts.", "RAM holds information briefly while the machine runs.",
                                     "Hard disks drives give permanent storage."]),
            "slides.pptx": make_pptx(["Routers forward packets across a network.", "A stack is a LIFO structure."]),
            "notes.docx": make_docx(["A queue is a FIFO structure.", "Queues are used in scheduling."]),
            "plain.txt": b"Binary search needs a sorted array.",
        }
        for name, data in files.items():
            self.assertEqual(self.upload(name, data, "CS101")["status"], "ok")
        self.assertEqual(len(database.list_documents()), 4)
        self.assertEqual({f.name.split("_", 1)[1] for f in (self.root / "up").iterdir()}, set(files))   # originals stored

        pdf_hit = self.engine.search("RAM information", "keyword")[0]
        self.assertEqual((pdf_hit["filename"], pdf_hit["location_type"], pdf_hit["location_number"]), ("lecture.pdf", "page", 2))
        ppt_hit = self.engine.search("routers packets", "keyword")[0]
        self.assertEqual((ppt_hit["filename"], ppt_hit["location_type"], ppt_hit["location_number"]), ("slides.pptx", "slide", 1))
        docx_hit = self.engine.search("queue fifo", "keyword")[0]
        self.assertEqual((docx_hit["filename"], docx_hit["location_type"]), ("notes.docx", None))
        self.assertEqual(self.engine.search("sorted array", "keyword")[0]["filename"], "plain.txt")
        self.assertEqual(self.engine.search("how does a machine hold data briefly", "semantic")[0]["filename"], "lecture.pdf")

        # invalid, empty, unsupported and duplicate uploads
        self.assertEqual(self.upload("empty.txt", b"")["status"], "error")
        self.assertEqual(self.upload("broken.pdf", b"%PDF-garbage")["status"], "error")
        self.assertEqual(self.upload("virus.exe", b"MZ")["status"], "error")
        self.assertEqual(self.upload("again.txt", files["plain.txt"])["status"], "duplicate")
        self.assertEqual(len(database.list_documents()), 4)

        # "restart": a fresh engine rebuilds from SQLite and reuses the saved embeddings
        calls = self.embedder.calls
        restarted = SearchEngine(self.embedder, self.root / "emb", model_name="fake")
        restarted.sync()
        self.assertEqual(self.embedder.calls, calls)
        self.assertEqual(restarted.search("RAM information", "keyword")[0]["location_number"], 2)
        self.assertEqual(restarted.index.passage_count, database.get_stats()["passages"])

        # delete the PDF: database, stored file, embeddings, index and Trie must all forget it
        doc = next(d for d in database.list_documents() if d["filename"] == "lecture.pdf")
        self.engine.remove_document(doc["id"])
        database.delete_document(doc["id"])
        self.assertEqual(database.get_passages(doc["id"]), [])
        self.assertFalse(Path(doc["stored_path"]).exists())
        self.assertFalse((self.root / "emb" / f"doc_{doc['id']}.npz").exists())
        self.assertEqual(self.engine.search("RAM information", "keyword"), [])
        self.assertEqual(self.engine.suggest("hold"), [])
        self.assertEqual(len(self.engine.vectors), self.engine.index.passage_count)
        self.assertEqual(self.engine.index.passage_count, database.get_stats()["passages"])


if __name__ == "__main__":
    unittest.main()
