import re
from html import escape

import streamlit as st

import database
from core.inverted_index import query_terms
from core.search_engine import SearchError, definition_regex, highlight_html, make_snippet
from views.ui import go_to, location_label, notice

MODES = ["Keyword", "Semantic"]
TOP_K_OPTIONS = [3, 5, 10, 20]
WORD_OPTIONS = {"Full passage": 0, "30 words": 30, "50 words": 50, "80 words": 80}


# ----- callbacks (they run before the page reruns) -----
def run_search():
    query = st.session_state.get("q", "").strip()
    if not query:
        st.session_state.pop("search", None)
        return
    search = {"query": query, "mode": st.session_state.get("mode", "Semantic"), "k": st.session_state.get("k", 5)}
    if search != st.session_state.get("search"):          # Enter + button click would otherwise log twice
        st.session_state.search = search
        database.add_search(query, search["mode"])


def clear_search():
    st.session_state.q = ""
    st.session_state.pop("search", None)


def pick_suggestion(word):
    st.session_state.q = re.sub(r"[A-Za-z0-9']+$", word + " ", st.session_state.q)


def rerun_history(query, mode=None):
    """Search again from the sidebar or the history page, then show the home page with the results."""
    if mode and mode.title() in MODES:
        st.session_state.mode = mode.title()
    st.session_state.q = query
    run_search()
    go_to("home")


# ----- rendering -----
def render_search(engine):
    last = st.session_state.get("search") or {}
    st.session_state.setdefault("q", last.get("query", ""))
    mode = st.session_state.get("mode") or st.session_state.get("_mode")      # widget state is dropped on other pages
    st.session_state.mode = mode if mode in MODES else "Semantic"
    k = st.session_state.get("k") or st.session_state.get("_k")
    st.session_state.k = k if k in TOP_K_OPTIONS else 5
    words = st.session_state.get("words") or st.session_state.get("_words")
    st.session_state.words = words if words in WORD_OPTIONS else "Full passage"

    st.markdown('<div class="search-head"><h2 class="section-title">What would you like to find?</h2>'
                '<p class="helper">Try a keyword or ask a question.</p></div>', unsafe_allow_html=True)
    c1, c2, c3 = st.columns([5, 1.3, 1])
    c1.text_input("Search", key="q", on_change=run_search, label_visibility="collapsed",
                  placeholder="e.g. How does semantic search find relevant notes?")
    c2.button("Search notes", on_click=run_search)
    c3.button("Clear", on_click=clear_search, key="clear_btn")

    render_suggestions(engine)

    o1, o2, o3, _ = st.columns([2.2, 1, 1.2, 0.6])
    o1.radio("Search mode", MODES, key="mode", horizontal=True)
    o2.selectbox("Top-K", TOP_K_OPTIONS, key="k")
    o3.selectbox("Words", list(WORD_OPTIONS), key="words")
    st.session_state._mode, st.session_state._k = st.session_state.mode, st.session_state.k
    st.session_state._words = st.session_state.words

    if st.session_state.get("search"):
        render_results(engine, st.session_state.search)


def render_suggestions(engine):
    """Trie autocomplete for the word being typed. (Streamlit sends the text on Enter or when you click away.)"""
    text = st.session_state.q
    words = re.findall(r"[A-Za-z0-9']+", text)
    suggestions = [w for w in engine.suggest(text, 7) if words and w != words[-1].lower()][:6]
    if suggestions:
        with st.container(key="suggestions"):
            cols = st.columns([1] * len(suggestions) + [max(6 - len(suggestions), 1)])
            for i, word in enumerate(suggestions):
                cols[i].button(word, key=f"sug_{i}", on_click=pick_suggestion, args=(word,))


def render_results(engine, search):
    if engine.index.passage_count == 0:
        return notice("No notes yet. Upload a document first, then search.")
    try:
        results = engine.search(search["query"], search["mode"], search["k"])
    except SearchError as err:
        return notice(str(err))
    if not results:
        return notice("No matching passages found. Try different words or Semantic mode.")
    terms, max_words = query_terms(search["query"]), WORD_OPTIONS[st.session_state.get("words", "Full passage")]
    rx = definition_regex(search["query"])
    cards = "".join(
        f'<article class="result"><div class="result-head"><span class="rank">#{r["rank"]}</span>'
        f'<span class="result-src"><b>{escape(r["filename"])}</b> · {escape(location_label(r))}</span>'
        f'{"<span class=tag>Definition</span>" if r["definition"] else ""}'
        f'<span class="score">{r["score"]:.2f}</span></div>'
        f'<p>{highlight_html(make_snippet(r["text"], terms, max_words, rx if r["definition"] else None), terms)}</p></article>' for r in results)
    st.markdown(f'<p class="library">{len(results)} result(s) for “{escape(search["query"])}” · {search["mode"]} mode</p>'
                f'<div class="results">{cards}</div>', unsafe_allow_html=True)
