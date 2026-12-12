# AI Semantic Search Engine for Course Notes (CourseNote AI)

Upload lecture notes (PDF, DOCX, PPTX, TXT) and find the right passages with keyword or semantic search.
It is a **search system, not a chatbot**: every result is a passage taken from your own notes, with its file name and
page/slide number.

## Install and run

```bash
python -m venv venv
venv\Scripts\activate          # Windows   (Mac/Linux: source venv/bin/activate)
pip install -r requirements.txt
streamlit run app.py
```

The first run downloads the `all-MiniLM-L6-v2` model (a few hundred MB, needs internet once). Without it, keyword
search still works and semantic search shows a clear message.

Run the tests: `python -m unittest tests.test_core -v`

## Folder structure

```
AI-Semantic-Search/
├── app.py                  Page shell: theme, top bar, navigation, search-engine cache
├── config.py               Data folder (set DATA_DIR to move it to a persistent disk)
├── database.py             SQLite: documents, passages, search history, counters
├── requirements.txt
├── README.md
├── .streamlit/config.toml  Dark theme
├── assets/style.css        All custom HTML/CSS styling (matches index.html, dark)
├── core/
│   ├── document_processor.py   Extract, clean, tokenize, split into passages, ingest
│   ├── inverted_index.py       Hash-map inverted index
│   ├── trie.py                 Trie autocomplete
│   ├── min_heap.py             Min-Heap + Top-K
│   └── search_engine.py        TF-IDF, embeddings, cosine similarity
├── views/                  (Streamlit treats a folder named "pages" specially, so it is "views")
│   ├── home.py             Main page: hero, upload, search and results
│   ├── upload_notes.py     Upload part of the main page
│   ├── search_notes.py     Search part of the main page (autocomplete, results)
│   ├── search_history.py   Full search-history page
│   ├── manage_documents.py Full documents page (list and delete)
│   ├── sidebar.py          Collapsible sidebar: last 3 searches and documents + "See more"
│   └── ui.py               Small shared helpers
├── data/                   Created automatically
│   ├── app.db              SQLite database
│   ├── uploaded_notes/     Original files
│   └── embeddings/         One .npz of sentence embeddings per document
└── tests/test_core.py
```

## The data structures

| Concept | Where | How it is used |
|---|---|---|
| **Hash map / Inverted index** | `core/inverted_index.py` | A Python `dict`: `word -> {passage_id: [positions]}`. Looking up a word is O(1). Each passage also remembers its words, so deleting a document removes exactly its entries. |
| **Trie** | `core/trie.py` | A tree with one node per letter. Autocomplete walks down the typed prefix and collects the words below it, instead of scanning every word. Suggestions are ordered by how many passages contain the word. |
| **TF-IDF** | `core/search_engine.py` | `TF = count / passage length`, `IDF = ln((N+1)/(df+1)) + 1`. Rare words count more than common ones. |
| **Sentence embeddings** | `core/search_engine.py` | `all-MiniLM-L6-v2` turns each passage into a vector once, at upload time. Vectors are saved in `data/embeddings/` and reused after a restart. |
| **Cosine similarity** | `core/search_engine.py` | Vectors are unit length, so cosine similarity is a dot product. It finds passages with the same meaning even when the wording differs. |
| **Min-Heap** | `core/min_heap.py` | A hand-written binary heap. `top_k` keeps only the K best results in a heap of size K (O(n log K)) and returns them best first. |

Extra ranking rule: for "what is X?" / "define X" questions, passages that actually define X ("X is a …") get a boost
(`DEFINITION_BOOST`) and a **Definition** badge, so a definition beats a quiz question that merely repeats the term.

## Deploying

**Streamlit Community Cloud (free, easiest)**
1. Push the project to a GitHub repository (`.gitignore` keeps your local data out).
2. Open share.streamlit.io, choose *New app*, select the repository, and set the main file to `app.py`.
3. In *Advanced settings* pick Python 3.11 or 3.12. Optionally add the secret `APP_PASSWORD = "your password"`.
4. Deploy. The first start installs PyTorch and downloads the model, so it takes a few minutes.

Things to know:
- **Data on Streamlit Community Cloud is temporary.** Uploaded files, the database and embeddings are lost when the app
  restarts or sleeps. Hosts with a persistent disk (set `DATA_DIR` to its path) keep them.
- **Everyone who opens the link sees the same documents and history.** Set `APP_PASSWORD` for anything private.
- `requirements.txt` installs the smaller CPU-only PyTorch. If installing locally fails because of its first two lines
  (`--extra-index-url ...` and `torch`), delete them and run `pip install torch` yourself.

## Settings you can change

Environment variables: `DATA_DIR` (where data is stored), `APP_PASSWORD` (optional login).
`core/document_processor.py`: `MAX_WORDS` (passage size) · `core/search_engine.py`: `MIN_SEMANTIC` (how similar is "related"), `DEFINITION_BOOST`.

## Completed features

- Upload PDF, DOCX, PPTX, TXT (multiple files); original names, real PDF page numbers and PPTX slide numbers kept
- Empty, corrupted, password-protected, scanned, unsupported and duplicate files are rejected with a clear message
- Inverted index, Trie autocomplete, TF-IDF, semantic search, Min-Heap Top-K
- Answer length option (full passage, 30, 50 or 80 words) that keeps the part you searched for visible
- Highlighted keywords, ranks, relevance scores, source file and page/slide on every result
- Document list with upload date and status; delete with full cleanup
- Collapsible sidebar with the 3 latest searches and documents; "See more" opens the full Search history or Documents page
- Search history (search again or clear) and a total-searches counter that survives clearing
- Everything persists in SQLite and local files; restarting does not re-embed anything

## Known limitations

- Keyword matching is exact: "storing" does not match "storage" (no stemming). Semantic mode covers this.
- Scanned or image-only PDFs have no text and are rejected (no OCR). Images inside slides are ignored.
- DOCX and TXT files have no fixed pages, so results say "Page/slide not available for this file type".
- Autocomplete suggestions appear when you press Enter or click away from the box, because Streamlit does not
  send text on every keystroke.
- Scores are relative to the other results of that search, so compare ranks, not scores across searches.
- The "what is X?" boost understands English definition sentences only.
- The index is rebuilt from SQLite when the app starts: instant for a course's worth of notes, slower for huge libraries.
- A local single-user app: no login and no sharing.
