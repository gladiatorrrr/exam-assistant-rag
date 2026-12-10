"""Phase 4, step 12: LangGraph basics with a toy example (no LLM, no database).

Run:  python src/toy_graph.py

Three ideas:
- STATE : a dict that flows through the graph. Each node returns the keys it changes.
- NODES : plain Python functions  state -> partial state update.
- EDGES : which node runs next. A CONDITIONAL edge calls a function that looks at
          the state and returns the name of the next node: this is how an agent "decides".

This graph: start with a number, double it until it's >= 20, then add one and stop.
"""
import operator
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph


class ToyState(TypedDict):
    number: int
    # Annotated[..., operator.add] = a "reducer": node updates are APPENDED to the
    # list instead of replacing it. LangGraph's message history works the same way.
    log: Annotated[list[str], operator.add]


def double(state: ToyState) -> dict:
    new = state["number"] * 2
    return {"number": new, "log": [f"double -> {new}"]}


def add_one(state: ToyState) -> dict:
    new = state["number"] + 1
    return {"number": new, "log": [f"add_one -> {new}"]}


def big_enough(state: ToyState) -> str:
    """The routing function: returns the NAME of the next node."""
    return "add_one" if state["number"] >= 20 else "double"


builder = StateGraph(ToyState)
builder.add_node("double", double)
builder.add_node("add_one", add_one)
builder.add_edge(START, "double")                      # always start by doubling
builder.add_conditional_edges("double", big_enough, ["double", "add_one"])  # loop or move on
builder.add_edge("add_one", END)
graph = builder.compile()

if __name__ == "__main__":
    result = graph.invoke({"number": 3, "log": []})
    print("\n".join(result["log"]))
    print("final:", result["number"])
    print("\nGraph structure (Mermaid):")
    print(graph.get_graph().draw_mermaid())
