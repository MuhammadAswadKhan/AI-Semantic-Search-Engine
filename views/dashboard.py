from html import escape

import streamlit as st

import database
from views.ui import go_to


def render(engine):
    st.markdown("""
<div class="page"><section class="hero">
  <div class="eyebrow">Your study companion</div>
  <h1>AI Semantic<br><span class="accent">Search Engine</span></h1>
  <p class="intro">Find the right ideas in your lecture notes. Ask a question in your own words and quickly discover the passages that matter.</p>
</section></div>""", unsafe_allow_html=True)

    stats = database.get_stats()
    cards = [(stats["documents"], "Documents"), (stats["passages"], "Indexed passages"),
             (engine.index.vocabulary_size, "Searchable words"), (stats["searches"], "Searches")]
    st.markdown('<div class="stats">' + "".join(
        f'<div class="stat"><b>{n}</b><span>{label}</span></div>' for n, label in cards) + "</div>",
        unsafe_allow_html=True)

    with st.container(key="actions"):
        c1, c2 = st.columns(2)
        c1.button("Upload notes ↑", on_click=go_to, args=("Upload",), use_container_width=True)
        c2.button("Search notes →", on_click=go_to, args=("Search",), use_container_width=True)

    recent = database.get_search_history(5)
    if recent:
        items = "".join(f'<li><span>{escape(h["query"])}</span><small>{escape(h["mode"] or "")}</small></li>' for h in recent)
        st.markdown(f'<div class="recent"><h3>Recent searches</h3><ul>{items}</ul></div>', unsafe_allow_html=True)

    st.markdown("""
<div class="features">
  <article class="feature"><div class="feature-icon">⌕</div><strong>Search by meaning</strong><p>Ask in natural language, even when your notes use different words.</p></article>
  <article class="feature"><div class="feature-icon">✦</div><strong>Clear, ranked results</strong><p>Bring the most relevant passages to the top of your results.</p></article>
  <article class="feature"><div class="feature-icon">▤</div><strong>Know the source</strong><p>See a highlighted passage with its document and page details.</p></article>
</div>
<div class="site-footer">Built to help you spend less time searching and more time learning.</div>""", unsafe_allow_html=True)
