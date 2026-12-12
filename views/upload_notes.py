from html import escape

import streamlit as st

import database
from core.document_processor import ingest


def render_upload(engine):
    """Upload part of the home page."""
    st.session_state.setdefault("uploader_key", 0)
    st.markdown('<h2 class="section-title">Start with your course notes</h2>'
                '<p class="helper">Upload a document, then search for a topic or ask a question.</p>',
                unsafe_allow_html=True)
    files = st.file_uploader("Upload notes", type=["pdf", "docx", "pptx", "txt"], accept_multiple_files=True,
                             label_visibility="collapsed", key=f"uploader_{st.session_state.uploader_key}")
    if files:
        button_col, _ = st.columns([1.6, 4])
        if button_col.button(f"Process {len(files)} file{'s' if len(files) > 1 else ''}"):
            with st.spinner("Extracting text and generating embeddings..."):
                batch = []
                for f in files:
                    result = ingest(f.name, f.getvalue())
                    if result["status"] == "ok":
                        engine.add_document(result["document_id"])
                        if engine.embedding_error:
                            result["message"] += " Keyword search is ready; semantic search needs the model: " + engine.embedding_error
                    batch.append((f.name, result))
                st.session_state.last_results = batch
            st.session_state.uploader_key += 1      # clears the uploader
            st.rerun()
    results = st.session_state.get("last_results")
    if results:
        rows = "".join(f'<div class="status-row {r["status"]}"><b>{escape(name)}</b><span>{escape(r["message"])}</span></div>'
                       for name, r in results)
        st.markdown(f'<div class="status-list">{rows}</div>', unsafe_allow_html=True)
    stats = database.get_stats()
    st.markdown(f'<div class="library">{stats["documents"]} document(s) · {stats["passages"]} passage(s) stored</div>',
                unsafe_allow_html=True)
