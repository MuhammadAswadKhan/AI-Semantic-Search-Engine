import streamlit as st

from views.search_notes import render_search
from views.upload_notes import render_upload


def render(engine):
    st.markdown("""
<div class="page"><section class="hero">
  <div class="eyebrow">Your study companion</div>
  <h1>AI Semantic<br><span class="accent">Search Engine</span></h1>
  <p class="intro">Find the right ideas in your lecture notes. Ask a question in your own words and quickly discover the passages that matter.</p>
</section></div>""", unsafe_allow_html=True)

    with st.container(key="workspace"):
        render_upload(engine)
        render_search(engine)

    st.markdown("""
<div class="features">
  <article class="feature"><div class="feature-icon">⌕</div><strong>Search by meaning</strong><p>Ask in natural language, even when your notes use different words.</p></article>
  <article class="feature"><div class="feature-icon">✦</div><strong>Clear, ranked results</strong><p>Bring the most relevant passages to the top of your results.</p></article>
  <article class="feature"><div class="feature-icon">▤</div><strong>Know the source</strong><p>See a highlighted passage with its document and page details.</p></article>
</div>
<div class="site-footer">Built to help you spend less time searching and more time learning.</div>""", unsafe_allow_html=True)
