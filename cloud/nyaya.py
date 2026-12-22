"""Streamlit entry point for the existing Nyaya AI backend."""
import json
import os
from pathlib import Path
import sys
import uuid

import streamlit as st

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
st.set_page_config(page_title="Nyaya AI | Karnataka", page_icon="⚖️")
from backend import retriever
from backend.document_analyzer import analyze_document
from backend.language import answer_language, normalize_question, finalize_language
from backend.llm import generate_response
from backend.memory import resolve_question
from backend.rate_limit import SlidingWindowLimiter
from scripts import build_vector_db as builder


@st.cache_resource
def limiter():
    return SlidingWindowLimiter({"/ask": 4, "/analyze-document": 2}, global_limit=10)


@st.cache_resource(show_spinner="Preparing the Karnataka Acts for search…")
def index():
    builder.DATASET_PATH = HERE / "acts.json"
    with retriever.DB_LOCK:
        builder.build_vector_database()
    return True


def guard(route):
    if not os.getenv("GROQ_API_KEY"):
        st.warning("AI responses are unavailable until the host configures Groq.")
        st.stop()
    wait = limiter().allow(st.session_state.visitor, route)
    if wait:
        st.warning(f"Please wait {wait} seconds before trying again.")
        st.stop()


st.session_state.setdefault("visitor", uuid.uuid4().hex)
st.session_state.setdefault("chat", [])
st.caption("KARNATAKA   /   LEGAL RESEARCH")
st.title("Nyaya AI")
st.write("Explore the Rent, Land Reforms and Shops Acts or review a PDF.")
st.caption("Legal information only. Check the current law and original sources. Questions and relevant excerpts go to Groq. Keep private details out of this public app.")
pref = st.selectbox("Response language", ["auto","en","kn","hi"],
                    format_func={"auto":"Automatic","en":"English","kn":"Kannada","hi":"Hindi"}.get)
ask, review, browse = st.tabs(["Ask a question", "Review a PDF", "Browse the Acts"])
with ask:
    if st.button("Clear conversation"):
        st.session_state.chat = []
    for q, topic, answer, refs in st.session_state.chat:
        st.chat_message("user").text(q)
        with st.chat_message("assistant"):
            st.text(answer)
            for ref in refs:
                st.caption(f"[{ref['citation']}] {ref['document']} · PDF page {ref['page']}")
    with st.form("question", clear_on_submit=True):
        q = st.text_input("Legal question", max_chars=800,
                          placeholder="What are the grounds for eviction under the Karnataka Rent Act?")
        run = st.form_submit_button("Ask Nyaya AI", type="primary")
    if run and q.strip():
        guard("/ask")
        try:
            index()
            with st.spinner("Checking the relevant provisions…"):
                lang = answer_language(q, pref)
                english = normalize_question(q)
                topic = resolve_question(english, [x[1] for x in st.session_state.chat])
                answer, refs = generate_response(english, topic, lang)
                answer, refs = finalize_language(answer, refs, lang)
                st.session_state.chat = (st.session_state.chat + [(q, topic, answer, refs)])[-6:]
            st.rerun()
        except Exception as exc:
            print("Question failed:", type(exc).__name__)
            st.error("Could not complete the search. Try again shortly or browse the Acts.")
with review:
    st.write("Use a non-confidential, text-based PDF of up to 15 pages and 5 MB.")
    with st.form("pdf"):
        doc = st.file_uploader("Public or sample document", type=["pdf"])
        op = st.radio("Task", ["summary","clauses","question"], horizontal=True)
        query = st.text_input("Question for the document (question mode only)", max_chars=800)
        consent = st.checkbox("I agree to send extracted text and my question to Groq.")
        submit = st.form_submit_button("Analyze PDF", type="primary")
    if submit:
        if not consent or not doc or doc.size > 5*1024**2 or (op=="question" and not query.strip()):
            st.warning("Check the file, question and consent before continuing.")
        else:
            guard("/analyze-document")
            try:
                with st.spinner("Reviewing the document…"):
                    result = analyze_document(doc.getvalue(), op, query if op=="question" else "", pref)
                st.text(result["answer"])
                if result["missing_pages"]:
                    st.warning("Some pages could not be read.")
            except Exception as exc:
                print("Document review failed:", type(exc).__name__)
                st.error("Review failed. Check that the PDF contains selectable text and try again.")
with browse:
    rows = json.loads((HERE/"acts.json").read_text(encoding="utf-8"))
    act = st.selectbox("Act", sorted({r["document"] for r in rows}))
    term = st.text_input("Search for a word or phrase", max_chars=120)
    hits = [r for r in rows if r["document"]==act and term.strip().casefold() in r["text"].casefold()]
    pages = sorted({r["page"] for r in hits})
    if pages:
        page = st.selectbox("Matching PDF page", pages)
        for row in hits:
            if row["page"]==page:
                st.text(row["text"])
    else:
        st.info("No matching passages. Try a shorter phrase.")
