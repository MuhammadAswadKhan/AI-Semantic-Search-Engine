from html import escape

import streamlit as st

import database
from views.search_notes import rerun_history
from views.ui import go_to

RECENT = 3


def render():
    """Collapsible sidebar: the 3 latest searches and documents, each with a 'See more' button."""
    with st.sidebar:
        st.markdown('<div class="side-brand"><span class="brand-mark">⌕</span><b>CourseNote AI</b></div>', unsafe_allow_html=True)

        st.markdown('<div class="side-title">Search history</div>', unsafe_allow_html=True)
        with st.container(key="side_history"):
            recent, seen = [], set()
            for item in database.get_search_history(30):
                if item["query"] not in seen:
                    seen.add(item["query"])
                    recent.append(item)
            if not recent:
                st.markdown('<div class="side-empty">No searches yet.</div>', unsafe_allow_html=True)
            for i, item in enumerate(recent[:RECENT]):
                st.button(item["query"], key=f"side_q_{i}", on_click=rerun_history, args=(item["query"], item["mode"]))
            st.button("See more →", key="side_more_history", on_click=go_to, args=("history",))

        st.markdown('<div class="side-title">Documents</div>', unsafe_allow_html=True)
        with st.container(key="side_docs"):
            docs = database.list_documents()[:RECENT]
            if not docs:
                st.markdown('<div class="side-empty">No documents yet.</div>', unsafe_allow_html=True)
            for doc in docs:
                st.markdown(f'<div class="side-doc"><b>{escape(doc["filename"])}</b>'
                            f'<small>{doc["file_type"].upper()} · {doc["passage_count"]} passages</small></div>',
                            unsafe_allow_html=True)
            st.button("See more →", key="side_more_docs", on_click=go_to, args=("documents",))
