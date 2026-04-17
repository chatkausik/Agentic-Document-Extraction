"""Streamlit UI for the Claude Document Extractor.

Talks to the FastAPI backend at ``API_BASE_URL`` (default http://127.0.0.1:8000).
Run with ``streamlit run ui/streamlit_app.py`` after starting the API.
"""
from __future__ import annotations

import json
import os
from typing import Any

import httpx
import pandas as pd
import streamlit as st
from dotenv import load_dotenv

load_dotenv()

API = os.getenv("API_BASE_URL", "http://127.0.0.1:8000")

st.set_page_config(page_title="Claude Document Extractor", layout="wide", page_icon=":page_facing_up:")

st.title("Claude Document Extractor")
st.caption("Parse PDFs → draft an extraction schema → extract → evaluate → auto-refine. Powered by Claude.")


# ---------- session state ----------
def _init_state() -> None:
    st.session_state.setdefault("uploaded_doc_ids", [])
    st.session_state.setdefault("parsed", {})  # doc_id -> markdown
    st.session_state.setdefault("current_schema", None)
    st.session_state.setdefault("current_schema_version", None)
    st.session_state.setdefault("extractions", {})  # doc_id -> json
    st.session_state.setdefault("report", None)
    st.session_state.setdefault("history", [])  # [{version, accuracy, ...}]


_init_state()


def _api_get(path: str) -> Any:
    r = httpx.get(f"{API}{path}", timeout=30)
    r.raise_for_status()
    return r.json()


def _api_post(path: str, json_body: dict | None = None, files: dict | None = None, timeout: float = 600) -> Any:
    r = httpx.post(f"{API}{path}", json=json_body, files=files, timeout=timeout)
    r.raise_for_status()
    return r.json()


# ---------- sidebar ----------
with st.sidebar:
    st.header("Status")
    try:
        _api_get("/health")
        st.success(f"API up at {API}")
    except Exception as exc:  # noqa: BLE001
        st.error(f"API unreachable: {exc}")
    if st.button("Refresh doc list"):
        data = _api_get("/documents")
        st.session_state.uploaded_doc_ids = data["parsed"]
        st.rerun()
    st.write("**Parsed docs:**")
    for d in st.session_state.uploaded_doc_ids:
        st.caption(f"• {d}")


tab_upload, tab_schema, tab_extract, tab_refine, tab_chat = st.tabs(
    ["1. Upload & Parse", "2. Define Schema", "3. Extract", "4. Evaluate & Refine", "5. Chat"]
)


# ---------- Tab 1: Upload & Parse ----------
with tab_upload:
    st.subheader("Upload PDFs")
    files = st.file_uploader("Drop one or more PDFs", type=["pdf"], accept_multiple_files=True)
    if st.button("Parse uploaded files", disabled=not files):
        prog = st.progress(0.0)
        for i, f in enumerate(files):
            with st.spinner(f"Parsing {f.name}…"):
                resp = _api_post(
                    "/parse",
                    files={"file": (f.name, f.getvalue(), "application/pdf")},
                )
                st.session_state.parsed[resp["doc_id"]] = resp["markdown"]
                if resp["doc_id"] not in st.session_state.uploaded_doc_ids:
                    st.session_state.uploaded_doc_ids.append(resp["doc_id"])
            prog.progress((i + 1) / len(files))
        st.success(f"Parsed {len(files)} file(s).")

    if st.session_state.parsed:
        st.subheader("Parsed output")
        did = st.selectbox("Document", list(st.session_state.parsed.keys()))
        st.markdown(st.session_state.parsed[did])


# ---------- Tab 2: Define Schema ----------
with tab_schema:
    st.subheader("Natural-language extraction goal")
    goal = st.text_area(
        "Describe what to extract",
        value="Extract patient name, collection date (ISO), and every CBC metric as a number with its unit (WBC, RBC, hemoglobin, hematocrit, platelets, MCV, MCH, MCHC).",
        height=100,
    )
    sample = st.selectbox(
        "Sample document to learn from",
        st.session_state.uploaded_doc_ids or [""],
        disabled=not st.session_state.uploaded_doc_ids,
    )
    if st.button("Draft schema with Claude", disabled=not sample):
        with st.spinner("Claude is designing the schema…"):
            resp = _api_post("/build-schema", json_body={"sample_doc_id": sample, "nl_goal": goal})
        st.session_state.current_schema = resp["schema"]
        st.session_state.current_schema_version = resp["version"]
        st.success(f"Saved as schema_v{resp['version']}")

    if st.session_state.current_schema is not None:
        st.subheader(f"schema_v{st.session_state.current_schema_version}")
        edited = st.text_area(
            "JSON schema (editable)",
            value=json.dumps(st.session_state.current_schema, indent=2),
            height=400,
        )
        try:
            st.session_state.current_schema = json.loads(edited)
        except json.JSONDecodeError as exc:
            st.warning(f"Invalid JSON: {exc}")


# ---------- Tab 3: Extract ----------
with tab_extract:
    st.subheader("Run extraction")
    sv = st.session_state.current_schema_version
    if sv is None:
        st.info("Build a schema first.")
    else:
        chosen = st.multiselect(
            "Documents",
            st.session_state.uploaded_doc_ids,
            default=st.session_state.uploaded_doc_ids,
        )
        if st.button("Extract", disabled=not chosen):
            with st.spinner(f"Extracting {len(chosen)} doc(s) with schema_v{sv}…"):
                resp = _api_post(
                    "/extract",
                    json_body={"doc_ids": chosen, "schema_version": sv},
                )
            st.session_state.extractions = resp["extractions"]
            st.success(f"Extracted {len(resp['extractions'])} docs.")

    if st.session_state.extractions:
        st.subheader("Extractions")
        rows = []
        for did, data in st.session_state.extractions.items():
            flat = {"doc_id": did}
            for k, v in data.items():
                flat[k] = v if not isinstance(v, (dict, list)) else json.dumps(v)
            rows.append(flat)
        st.dataframe(pd.DataFrame(rows), use_container_width=True)
        with st.expander("Raw JSON"):
            st.json(st.session_state.extractions)


# ---------- Tab 4: Evaluate & Refine ----------
with tab_refine:
    st.subheader("Evaluate against golden CSV")
    sv = st.session_state.current_schema_version
    if sv is None or not st.session_state.extractions:
        st.info("Extract first (tab 3).")
    else:
        if st.button("Evaluate"):
            with st.spinner("Scoring…"):
                resp = _api_post("/evaluate", json_body={"schema_version": sv})
            st.session_state.report = resp
            st.session_state.history.append(
                {"version": resp["schema_version"], "accuracy": resp["overall_accuracy"]}
            )

    report = st.session_state.report
    if report:
        acc = report["overall_accuracy"]
        st.metric("Overall accuracy", f"{acc:.1%}", delta=f"target ≥ 95%")
        pfa = report["per_field_accuracy"]
        st.subheader("Per-field accuracy")
        df = pd.DataFrame(
            [{"field": k, "accuracy": v} for k, v in pfa.items()]
        ).sort_values("accuracy")
        st.bar_chart(df.set_index("field"))
        with st.expander(f"Failures ({len(report['failures'])})"):
            st.dataframe(pd.DataFrame(report["failures"]), use_container_width=True)

    st.divider()
    st.subheader("Auto-refine loop")
    if st.button("Run full refinement loop (parse → schema → extract → evaluate → refine × N)"):
        if not st.session_state.uploaded_doc_ids:
            st.warning("Upload documents first.")
        else:
            payload = {
                "doc_ids": st.session_state.uploaded_doc_ids,
                "nl_goal": goal if "goal" in dir() else "extract all fields",
                "max_iters": 5,
            }
            with st.spinner("Starting pipeline…"):
                start = _api_post("/run-pipeline", json_body=payload)
            pid = start["pipeline_id"]
            st.info(f"pipeline_id = {pid}")
            log_area = st.empty()
            log_lines: list[str] = []
            with httpx.stream("GET", f"{API}/events/{pid}", timeout=None) as resp:
                for line in resp.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    payload = json.loads(line[5:].strip())
                    log_lines.append(f"[{payload['stage']}] {payload['message']}")
                    log_area.code("\n".join(log_lines[-40:]))
                    if payload["stage"] == "result":
                        st.session_state.history = payload["data"].get("history", [])
                        st.success(
                            f"Done in {payload['data']['iterations']} iters — "
                            f"final acc={payload['data']['final_accuracy']:.1%} "
                            f"({payload['data']['stopped_reason']})"
                        )
                        break
                    if payload["stage"] == "error":
                        st.error(payload["message"])
                        break

    if st.session_state.history:
        st.subheader("Accuracy across schema versions")
        hist_df = pd.DataFrame(st.session_state.history)
        st.line_chart(hist_df.set_index("version")["accuracy"])


# ---------- Tab 5: Chat ----------
with tab_chat:
    st.subheader("Chat with your documents")

    st.session_state.setdefault("chat_history", [])  # [{"role", "content"}]

    docs_available = st.session_state.uploaded_doc_ids
    if not docs_available:
        st.info("Upload and parse documents first (tab 1).")
    else:
        col1, col2 = st.columns([3, 1])
        with col1:
            selected_chat_docs = st.multiselect(
                "Documents in scope",
                docs_available,
                default=docs_available,
                key="chat_docs",
            )
        with col2:
            chat_sv = st.selectbox(
                "Schema version (optional)",
                [None] + list(range(1, (st.session_state.current_schema_version or 0) + 1)),
                key="chat_sv",
            )

        # Render history
        for msg in st.session_state.chat_history:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])

        user_input = st.chat_input("Ask something about your documents…")
        if user_input:
            st.session_state.chat_history.append({"role": "user", "content": user_input})
            with st.chat_message("user"):
                st.markdown(user_input)

            with st.chat_message("assistant"):
                with st.spinner("Thinking…"):
                    payload = {
                        "message": user_input,
                        "history": st.session_state.chat_history[:-1],
                        "doc_ids": selected_chat_docs,
                        "schema_version": chat_sv,
                    }
                    resp = _api_post("/chat", json_body=payload)
                reply = resp["reply"]
                st.markdown(reply)
            st.session_state.chat_history.append({"role": "assistant", "content": reply})

        if st.session_state.chat_history and st.button("Clear chat"):
            st.session_state.chat_history = []
            st.rerun()
