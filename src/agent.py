"""Phase 4, steps 13-14: the router agent, built with LangGraph.

                 ┌────────► count ───┐
  START ► router ┼────────► search ──┼──► respond ► END
                 ├────────► explain ─┴──────────────► END
                 └────────► chat ───────────────────► END

- router : the LLM reads the conversation and returns a JSON "Route" (which kind of
           question + its parameters). It does NOT answer; it only decides.
- count  : SQL tools (topic_stats / most_repeated / year_coverage). Exact numbers.
- search : the retrieval pipeline (retrieval.py): metadata filters -> hybrid search
           (vector + full-text) -> cross-encoder rerank.
- explain: generates a mark-sized answer, grounded in similar past questions
           (found with the same pipeline).
- respond: the LLM turns tool results into a readable reply, using ONLY that data.
- memory : an InMemorySaver checkpointer stores each conversation (thread_id), so a
           follow-up like "and for OS?" is routed with the earlier turns in view.

Why a router instead of letting the LLM call tools freely? Counting must be exact
(SQL, never the LLM's guess), the route is easy to TEST (Phase 7 eval measures it),
and every answer can say which tool produced it.
"""
import json
import re
from typing import Any, Literal, Optional

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_groq import ChatGroq
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, MessagesState, StateGraph
from pydantic import BaseModel

import llm  # also loads .env (GROQ_API_KEY)
from answer import generate_answer
from retrieval import Filters, parse_query, retrieve
from tools import most_repeated, topic_stats, year_coverage


class Route(BaseModel):
    """The router's decision. Pydantic validates it: a wrong value raises an error."""
    route: Literal["count", "search", "explain", "chat"]
    subject: Optional[Literal["dbms", "aoa", "os"]] = None
    metric: Optional[Literal["topic_stats", "most_repeated", "year_coverage"]] = None
    group_by: Optional[Literal["module", "topic", "subtopic"]] = None
    module: Optional[str] = None
    year: Optional[int] = None
    query: Optional[str] = None
    marks: Optional[int] = None


ROUTER_PROMPT = """You route questions for an assistant over Mumbai University Sem-4 exam
papers (subjects: dbms = Database Management System, aoa = Analysis of Algorithms,
os = Operating System; papers May 2022 - May 2025). Decide the route and fill the fields.

Routes:
- "count"  : counting / statistics / frequency / weightage / "most asked" / "most
             repeated" / "which papers do you have".
             metric: "topic_stats" (counts per module/topic/subtopic; set group_by),
                     "most_repeated" (questions asked in several papers),
                     "year_coverage" (which papers exist).
- "search" : find or list past questions about something ("questions on deadlock",
             "show 2024 SQL questions"). query = the search phrase.
- "explain": the user wants an answer, explanation or solution ("explain 2PL",
             "answer this 10 mark question ..."). query = the question to answer;
             marks if the user says it (5 or 10).
- "chat"   : greetings, thanks, or anything unrelated to these exam papers.

"Which TOPICS are asked most" is topic_stats with group_by "topic"; "which QUESTIONS
repeat" is most_repeated.

Fields: subject (dbms/aoa/os; infer it from the concept, e.g. ACID -> dbms, semaphore
-> os, knapsack -> aoa; null only if unclear), year (or null), module ("M1".."M6") ONLY
if the user names a module number, otherwise null.
Use the earlier conversation to fill missing fields: if the user previously talked
about dbms and now asks "what about the most repeated ones?", subject is still dbms.

Return JSON only, e.g.
{"route": "count", "subject": "dbms", "metric": "topic_stats", "group_by": "module",
 "module": null, "year": null, "query": null, "marks": null}"""

RESPOND_PROMPT = """You are an exam-prep assistant for Mumbai University students.
Answer the user's last message using ONLY the tool data below. Copy numbers exactly;
never invent questions, counts or years. If the data is empty, say nothing matching
was found and suggest a broader search. Be concise: a short intro line, then a list.
For questions, show year, session, q_no and marks. End with one line saying which
tool produced the data (e.g. "Source: SQL count over 5 DBMS papers")."""


class AgentState(MessagesState):
    route: dict
    result: Any


def chat_model(max_tokens=700):
    return ChatGroq(model=llm.TEXT_MODEL, temperature=0, max_tokens=max_tokens,
                    reasoning_effort="low", max_retries=3)


_router = chat_model(800).with_structured_output(Route, method="json_mode")
_writer = chat_model(2000)


def last_user_text(state):
    return next(m.content for m in reversed(state["messages"]) if isinstance(m, HumanMessage))


# ----------------------------------------------------------------------------- nodes
def router(state: AgentState) -> dict:
    history = state["messages"][-7:]  # recent turns are enough to resolve follow-ups
    decision = _router.invoke([SystemMessage(ROUTER_PROMPT), *history])
    # Guard: the LLM sometimes invents a module, and a wrong filter hides the right answers.
    said = " ".join(m.content for m in history if isinstance(m, HumanMessage))
    if not re.search(r"\b(module|unit|m)\s*-?\s*\d", said, re.IGNORECASE):
        decision.module = None
    return {"route": decision.model_dump()}


def count(state: AgentState) -> dict:
    r = state["route"]
    if r["metric"] == "year_coverage":
        return {"result": {"tool": "year_coverage", "rows": year_coverage(r["subject"])}}
    if not r["subject"]:
        return {"result": {"tool": "none", "error": "Ask the user which subject: DBMS, AOA or OS."}}
    if r["metric"] == "most_repeated":
        rows = most_repeated(r["subject"], module=r["module"], limit=10)
        return {"result": {"tool": "most_repeated", "rows": rows}}
    rows = topic_stats(r["subject"], by=r["group_by"] or "topic", module=r["module"])
    return {"result": {"tool": f"topic_stats by {r['group_by'] or 'topic'}", "rows": rows}}


def search(state: AgentState) -> dict:
    r = state["route"]
    # Filters the user TYPED ("10 mark numericals", "december 2023") come from the
    # rule-based parser; the router's fields (subject inferred from the concept,
    # or carried over from earlier turns) are added on top.
    _, typed = parse_query(last_user_text(state))
    filters = typed.merged_with(Filters(subject=r["subject"], year=r["year"], module=r["module"]))
    out = retrieve(r["query"] or last_user_text(state), filters, k=8)
    return {"result": {"tool": "retrieval (filters + hybrid + rerank)",
                       "filters": out["filters"], "rows": out["results"]}}


def explain(state: AgentState) -> dict:
    r = state["route"]
    question = r["query"] or last_user_text(state)
    similar = retrieve(question, Filters(subject=r["subject"]), k=3, auto_filters=False,
                       min_score=0.3)["results"]  # stricter: only clearly similar questions
    subject = r["subject"] or (similar[0]["subject"] if similar else "exam")
    marks = r["marks"] or (int(similar[0]["marks"]) if similar else 10)
    topic = similar[0]["topic"] if similar else None
    answer = generate_answer(question, marks, subject, similar=similar, topic=topic)
    if similar:
        seen = "; ".join(f"{q['year']} {q['session']} {q['q_no']}" for q in similar)
        answer += f"\n\n(Similar past questions: {seen})"
    return {"messages": [AIMessage(answer)], "result": {"tool": "answer", "rows": similar}}


def respond(state: AgentState) -> dict:
    data = json.dumps(state["result"], default=str, ensure_ascii=False)[:6000]
    reply = _writer.invoke([SystemMessage(RESPOND_PROMPT),
                            HumanMessage(f"User asked: {last_user_text(state)}\n\nTool data:\n{data}")])
    return {"messages": [AIMessage(reply.content)]}


def chat(state: AgentState) -> dict:
    reply = _writer.invoke([
        SystemMessage("You are a friendly exam-prep assistant for Mumbai University Sem-4 "
                      "DBMS, AOA and OS papers. Reply briefly. If the message is off-topic, "
                      "say what you can help with: topic stats, most repeated questions, "
                      "searching past questions, and mark-sized answers."),
        *state["messages"][-5:]])
    return {"messages": [AIMessage(reply.content)]}


def pick_route(state: AgentState) -> str:
    return state["route"]["route"]


# ----------------------------------------------------------------------------- graph
def build_graph():
    g = StateGraph(AgentState)
    for name, fn in [("router", router), ("count", count), ("search", search),
                     ("explain", explain), ("respond", respond), ("chat", chat)]:
        g.add_node(name, fn)
    g.add_edge(START, "router")
    g.add_conditional_edges("router", pick_route, ["count", "search", "explain", "chat"])
    g.add_edge("count", "respond")
    g.add_edge("search", "respond")
    g.add_edge("respond", END)
    g.add_edge("explain", END)
    g.add_edge("chat", END)
    return g.compile(checkpointer=InMemorySaver())


graph = build_graph()


def ask_full(question, thread_id="default"):
    """Send one message in a conversation. Returns (reply_text, route_dict, tool_result)."""
    out = graph.invoke({"messages": [HumanMessage(question)], "result": None},
                       config={"configurable": {"thread_id": thread_id}})
    return out["messages"][-1].content, out["route"], out.get("result")


def ask(question, thread_id="default"):
    """Send one message in a conversation. Returns (reply_text, route_dict)."""
    reply, route, _ = ask_full(question, thread_id)
    return reply, route
