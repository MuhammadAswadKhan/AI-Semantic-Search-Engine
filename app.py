import hmac
import os
from pathlib import Path

import streamlit as st

import database
from core.search_engine import SearchEngine
from views import home, manage_documents, search_history, sidebar

st.set_page_config(page_title="AI Semantic Search Engine", page_icon="⌕", layout="wide")
database.init_db()
st.session_state.setdefault("page", "home")

PAGES = {"home": home.render, "history": search_history.render, "documents": manage_documents.render}

# Streamlit draws the grey "keyboard focus" frame as a ::before overlay on its scroll container (<main id="stMain">),
# so it has to be switched off on that pseudo-element. Kept here so it always loads, whatever style.css contains.
FOCUS_FIX_CSS = """
main::before,main:focus-visible::before,#stMain::before,#stMain:focus-visible::before,.stMain::before,
[data-testid="stAppScrollToBottomContainer"]::before,[data-testid="stAppScrollToBottomContainer"]:focus-visible::before{
  content:none!important;display:none!important;box-shadow:none!important;border:0!important}
main:focus,main:focus-visible,#stMain:focus,#stMain:focus-visible{outline:none!important;box-shadow:none!important}
"""


@st.cache_resource(show_spinner="Loading search engine (the first run downloads the model)...")
def get_engine():
    """Built once per app session: index, Trie, cached embeddings and the sentence-transformer model."""
    engine = SearchEngine()
    engine.sync()
    return engine


css = (Path(__file__).parent / "assets" / "style.css").read_text(encoding="utf-8")
st.markdown(f"<style>{css}\n{FOCUS_FIX_CSS}</style>", unsafe_allow_html=True)

def unlocked():
    """Optional password for deployed copies: set APP_PASSWORD (environment variable or Streamlit secret)."""
    password = os.environ.get("APP_PASSWORD")
    if not password:
        try:
            password = st.secrets.get("APP_PASSWORD")
        except Exception:
            password = None
    if not password or st.session_state.get("unlocked"):
        return True
    with st.container(key="workspace"):
        st.markdown('<h2 class="section-title">Enter the password</h2><p class="helper">This copy of the app is private.</p>',
                    unsafe_allow_html=True)
        with st.form("login", border=False):
            typed = st.text_input("Password", type="password", placeholder="Password", label_visibility="collapsed")
            if st.form_submit_button("Unlock") and typed:
                if hmac.compare_digest(typed.encode(), str(password).encode()):
                    st.session_state.unlocked = True
                    st.rerun()
                st.error("Wrong password.")
    return False


st.markdown("""
<header class="topbar"><nav class="nav" aria-label="Main navigation">
  <div class="brand"><span class="brand-mark">⌕</span><span>CourseNote AI</span></div>
  <div class="nav-note">A smarter way to study your notes</div>
</nav></header>""", unsafe_allow_html=True)

if not unlocked():
    st.stop()
engine = get_engine()
sidebar.render()
PAGES.get(st.session_state.page, home.render)(engine)
