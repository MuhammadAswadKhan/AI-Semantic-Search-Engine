"""Small helpers shared by the pages. (The folder is named views/ because Streamlit treats pages/ as automatic multipage.)"""
from html import escape

import streamlit as st


def notice(text):
    st.markdown(f'<div class="notice">{escape(text)}</div>', unsafe_allow_html=True)


def go_to(page):
    """Button callback: show another page ('home', 'history' or 'documents')."""
    st.session_state.page = page


def location_label(result):
    if result["location_type"] and result["location_number"]:
        return f'{result["location_type"].title()} {result["location_number"]}'
    return "Page/slide not available for this file type"
