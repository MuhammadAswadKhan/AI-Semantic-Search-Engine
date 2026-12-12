from html import escape

import streamlit as st

import database
from views.ui import go_to, notice


def render(engine):
    docs = database.list_documents()
    with st.container(key="workspace"):
        st.button("← Back to search", on_click=go_to, args=("home",), key="back_docs")
        st.markdown('<h2 class="section-title">Your documents</h2>'
                    '<p class="helper">Deleting a document also removes its passages, embeddings and index entries.</p>',
                    unsafe_allow_html=True)
        if not docs:
            return notice("No documents yet. Go back and upload your notes.")
        if any(engine.document_status(d["id"]) == "pending" for d in docs):
            notice("Some documents are keyword-searchable but their embeddings are not ready"
                   + (f": {engine.embedding_error}" if engine.embedding_error else "."))
            st.button("Retry embeddings", on_click=engine.retry_embeddings)
        for doc in docs:
            render_row(engine, doc)


def render_row(engine, doc):
    ready = engine.document_status(doc["id"]) == "ready"
    meta = " · ".join([doc["file_type"].upper(), escape(doc["uploaded_at"][:16]) + " UTC", f'{doc["passage_count"]} passages'])
    with st.container(key=f"doc_{doc['id']}"):
        left, right = st.columns([6, 1])
        left.markdown(f'<div class="doc-info"><b>{escape(doc["filename"])}</b><small>{meta}</small></div>'
                      f'<span class="pill {"ok" if ready else "warn"}">{"Ready" if ready else "Keyword only"}</span>',
                      unsafe_allow_html=True)
        with right.popover("Delete"):
            st.write("Delete this document and all of its search data?")
            if st.button("Yes, delete", key=f"yes_{doc['id']}"):
                engine.remove_document(doc["id"])
                database.delete_document(doc["id"])
                st.toast(f"Deleted {doc['filename']}")
                st.rerun()
