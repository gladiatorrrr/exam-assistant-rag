"""Phase 7, step 20: Streamlit UI.   Run:  streamlit run src/app.py

Streamlit re-runs this whole script top to bottom on every click. Anything that
must survive between re-runs (the chat history, the conversation id) is kept in
st.session_state.
"""
import uuid

import pandas as pd
import streamlit as st

from mock_paper import format_paper, generate_mock_paper
from study_planner import format_plan, make_plan
from tools import hybrid_search, most_repeated, topic_stats, year_coverage

SUBJECTS = {"dbms": "Database Management System", "aoa": "Analysis of Algorithms",
            "os": "Operating System"}

st.set_page_config(page_title="MU Exam Assistant", layout="wide")
st.title("MU Sem-4 Exam Assistant")
st.caption("DBMS · AOA · OS — past papers May 2022 to May 2025. "
           "Counts come from SQL; answers marked AI-generated come from the LLM.")

tab_chat, tab_stats, tab_search, tab_mock, tab_plan = st.tabs(
    ["Chat", "Topic stats", "Search", "Mock paper", "Study plan"])

# ---------------------------------------------------------------- chat (the agent)
with tab_chat:
    if "thread_id" not in st.session_state:
        st.session_state.thread_id = str(uuid.uuid4())
        st.session_state.history = []
    if st.button("New conversation"):
        st.session_state.thread_id = str(uuid.uuid4())
        st.session_state.history = []

    for role, text, route in st.session_state.history:
        with st.chat_message(role):
            st.markdown(text)
            if route:
                st.caption(f"route: {route}")

    question = st.chat_input("Ask e.g. 'most repeated DBMS questions' or 'explain 2PL for 5 marks'")
    if question:
        from agent import ask  # imported lazily: the other tabs work even without an API key
        st.session_state.history.append(("user", question, None))
        with st.chat_message("user"):
            st.markdown(question)
        with st.chat_message("assistant"):
            with st.spinner("Thinking..."):
                try:
                    reply, route = ask(question, st.session_state.thread_id)
                    route_text = route["route"] + (f" · {route['metric']}" if route.get("metric") else "")
                except Exception as error:
                    reply, route_text = f"Sorry, something went wrong: {error}", "error"
            st.markdown(reply)
            st.caption(f"route: {route_text}")
        st.session_state.history.append(("assistant", reply, route_text))

# ---------------------------------------------------------------- stats (pure SQL)
with tab_stats:
    subject = st.selectbox("Subject", list(SUBJECTS), format_func=SUBJECTS.get, key="stats_subject")
    by = st.radio("Group by", ["module", "topic", "subtopic"], horizontal=True)
    rows = topic_stats(subject, by=by, limit=20)
    if rows:
        df = pd.DataFrame(rows)
        st.bar_chart(df.set_index("name")["total_marks"], horizontal=True)
        st.dataframe(df, hide_index=True, width="stretch")
    st.subheader("Most repeated questions")
    repeated = most_repeated(subject, limit=15)
    if repeated:
        st.dataframe(pd.DataFrame(repeated)[["times_asked", "canonical_text", "topic", "occurrences"]],
                     hide_index=True, width="stretch")
    else:
        st.info("No question appears in more than one paper yet.")
    with st.expander("Papers in the database"):
        st.dataframe(pd.DataFrame(year_coverage()), hide_index=True)

# ---------------------------------------------------------------- search
with tab_search:
    col1, col2, col3 = st.columns([3, 1, 1])
    query = col1.text_input("Search past questions", "deadlock")
    s_subject = col2.selectbox("Subject", ["any"] + list(SUBJECTS), key="search_subject")
    year = col3.selectbox("Year", ["any", 2022, 2023, 2024, 2025])
    if query:
        hits = hybrid_search(query, subject=None if s_subject == "any" else s_subject,
                             year=None if year == "any" else year, k=10)
        for h in hits:
            st.markdown(f"**{h['subject'].upper()} {h['year']} {h['session']} {h['q_no']}** "
                        f"· {h['marks']:g} marks · _{h['topic']}_")
            st.text(h["text"][:500])

# ---------------------------------------------------------------- mock paper
with tab_mock:
    m_subject = st.selectbox("Subject", list(SUBJECTS), format_func=SUBJECTS.get, key="mock_subject")
    seed = st.number_input("Seed (same seed = same paper)", value=1, step=1)
    if st.button("Generate mock paper"):
        st.text(format_paper(m_subject, generate_mock_paper(m_subject, int(seed))))

# ---------------------------------------------------------------- study plan
with tab_plan:
    p_subject = st.selectbox("Subject", list(SUBJECTS), format_func=SUBJECTS.get, key="plan_subject")
    days = st.slider("Days left", 1, 30, 10)
    hours = st.slider("Hours per day", 1, 10, 3)
    if st.button("Make plan"):
        st.text(format_plan(p_subject, make_plan(p_subject, days, hours)))
