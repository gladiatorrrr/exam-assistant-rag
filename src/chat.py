"""Talk to the agent in the terminal.  Run:  python src/chat.py   (type 'quit' to stop)

All messages in one run share a thread_id, so the agent remembers the conversation.
"""
import uuid

from agent import ask

if __name__ == "__main__":
    thread_id = str(uuid.uuid4())  # a new conversation each time you start the program
    print("MU exam assistant (DBMS / AOA / OS). Type 'quit' to exit.\n")
    while True:
        question = input("you> ").strip()
        if question.lower() in {"quit", "exit"}:
            break
        if not question:
            continue
        reply, route = ask(question, thread_id)
        print(f"\n[route: {route['route']}"
              f"{', ' + route['metric'] if route.get('metric') else ''}"
              f"{', subject=' + route['subject'] if route.get('subject') else ''}]")
        print(reply, "\n")
