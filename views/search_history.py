from html import escape

import streamlit as st

import database
from views.search_notes import rerun_history
from views.ui import go_to, notice


def render(engine):
    history = database.get_search_history(200)
    with st.container(key="workspace"):
        st.button("← Back to search", on_click=go_to, args=("home",), key="back_history")
        st.markdown('<h2 class="section-title">Search history</h2>'
                    f'<p class="helper">{len(history)} saved search(es) · {database.get_stats()["searches"]} searches in total</p>',
                    unsafe_allow_html=True)
        if not history:
            return notice("No searches yet. Search your notes and they will appear here.")
        for item in history:
            with st.container(key=f"hrow_{item['id']}"):
                left, right = st.columns([6, 1.4])
                left.markdown(f'<div class="doc-info"><b>{escape(item["query"])}</b>'
                              f'<small>{escape((item["mode"] or "").title())} · {escape(item["searched_at"][:16])} UTC</small></div>',
                              unsafe_allow_html=True)
                right.button("Search again", key=f"again_{item['id']}", on_click=rerun_history,
                             args=(item["query"], item["mode"]))
        st.button("Clear history", on_click=database.clear_search_history, key="clear_history")
