"""The backend: a FastAPI web API that the React frontend calls.

Run (development):  uvicorn api:app --app-dir src --reload --port 8000
Docs (auto-made):   http://localhost:8000/docs   <- try every endpoint in the browser

Why an API between React and Python?
React runs in the BROWSER; our search, database and LLM code run in Python on the
SERVER. The browser can't import Python, and must never see the database password
or the Groq key. So the browser sends HTTP requests (JSON in, JSON out) and the
server does the work. Any other client (a mobile app, a CLI) can reuse the same API.

Why FastAPI? It turns type hints into validation + docs for free: if the frontend
sends {"k": "ten"}, FastAPI rejects it with a clear 422 error before our code runs.

Endpoints are plain `def` (not `async def`) because our database/model code is
blocking; FastAPI runs plain `def` endpoints in a thread pool so one slow request
doesn't freeze the others.
"""
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from llm import PROJECT_ROOT
from mock_paper import generate_mock_paper
from retrieval import Filters, reranker, retrieve
from study_planner import make_plan
from tools import most_repeated, topic_stats, year_coverage

log = logging.getLogger("api")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

Subject = Literal["dbms", "aoa", "os"]
SUBJECT_NAMES = {"dbms": "Database Management System", "aoa": "Analysis of Algorithms",
                 "os": "Operating System"}

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Runs once at startup (before `yield`) and once at shutdown (after it).
    We load the embedding + reranker models here, so the FIRST user doesn't wait for it."""
    try:
        reranker()
        retrieve("warm up", k=1)
    except Exception as error:  # DB down: the server still starts; /api/health says why
        log.warning("warm-up failed: %s", error)
    yield


app = FastAPI(title="MU Exam Assistant API", version="2.0", lifespan=lifespan)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    """One log line per request: method, path, status, time. Basic observability."""
    t0 = time.perf_counter()
    response = await call_next(request)
    ms = (time.perf_counter() - t0) * 1000
    log.info("%s %s -> %s (%.0f ms)", request.method, request.url.path, response.status_code, ms)
    return response


# ------------------------------------------------------------------- request models
class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=300)
    subject: Optional[Subject] = None
    year: Optional[int] = Field(None, ge=2000, le=2100)
    session: Optional[Literal["may", "december"]] = None
    module: Optional[str] = None
    qtype: Optional[Literal["theory", "numerical", "diagram", "compare"]] = None
    marks: Optional[int] = Field(None, ge=1, le=20)
    k: int = Field(10, ge=1, le=30)
    rerank: bool = True
    auto_filters: bool = True


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    thread_id: Optional[str] = None  # None = start a new conversation


class PlanRequest(BaseModel):
    subject: Subject
    days: int = Field(ge=1, le=60)
    hours: int = Field(3, ge=1, le=16)


# ------------------------------------------------------------------- endpoints
@app.get("/api/health")
def health():
    """Is the server up, and can it reach the database? Used by Docker/monitoring."""
    try:
        rows = year_coverage()
        return {"status": "ok", "papers": len(rows), "questions": sum(r["questions"] for r in rows)}
    except Exception as error:
        raise HTTPException(503, f"database unavailable: {error}")


@app.get("/api/meta")
def meta():
    """Everything the frontend needs to build its dropdowns."""
    subjects = []
    for code, name in SUBJECT_NAMES.items():
        syllabus = json.loads((PROJECT_ROOT / "data" / "syllabus" / f"{code}.json").read_text())
        subjects.append({"code": code, "name": name, "modules": list(syllabus["modules"])})
    return {"subjects": subjects, "papers": year_coverage(),
            "types": ["theory", "numerical", "diagram", "compare"]}


@app.post("/api/search")
def search(req: SearchRequest):
    """The retrieval pipeline: metadata filters -> hybrid search -> rerank."""
    filters = Filters(subject=req.subject, year=req.year, session=req.session,
                      module=req.module, qtype=req.qtype, marks=req.marks)
    return retrieve(req.query, filters, k=req.k, use_rerank=req.rerank,
                    auto_filters=req.auto_filters)


@app.post("/api/chat")
def chat(req: ChatRequest):
    """One turn of the LangGraph agent. The thread_id ties turns into one conversation."""
    from agent import ask_full  # lazy: the rest of the API works without a Groq key
    thread_id = req.thread_id or str(uuid.uuid4())
    try:
        reply, route, result = ask_full(req.message, thread_id)
    except Exception as error:
        log.exception("chat failed")
        raise HTTPException(502, f"The language model call failed: {error}")
    rows = (result or {}).get("rows") or []
    sources = [r for r in rows if isinstance(r, dict) and "q_no" in r][:8]
    return {"thread_id": thread_id, "reply": reply, "route": route,
            "tool": (result or {}).get("tool"), "sources": sources}


@app.get("/api/stats/{subject}")
def stats(subject: Subject, by: Literal["module", "topic", "subtopic"] = "module"):
    return {"rows": topic_stats(subject, by=by, limit=25)}


@app.get("/api/repeated/{subject}")
def repeated(subject: Subject, limit: int = 15):
    return {"rows": most_repeated(subject, limit=limit)}


@app.get("/api/mock-paper/{subject}")
def mock_paper(subject: Subject, seed: Optional[int] = None):
    seed = seed if seed is not None else int(time.time()) % 100000
    paper = generate_mock_paper(subject, seed)
    keep = ("text", "marks", "module", "topic", "times_asked")
    return {"seed": seed, "subject": subject,
            "questions": [{"q_no": q, "parts": [{k: p.get(k) for k in keep} for p in parts]}
                          for q, parts in paper.items()]}


@app.post("/api/study-plan")
def study_plan(req: PlanRequest):
    return {"days": make_plan(req.subject, req.days, req.hours)}


# ------------------------------------------------------------------- the React app
# In production the React app is built once (npm run build -> frontend/dist) and
# served by this same server, so there is ONE thing to deploy and no CORS setup.
DIST = PROJECT_ROOT / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        """Any non-API URL returns index.html; React decides what to show."""
        if path.startswith("api/"):
            raise HTTPException(404)
        return FileResponse(DIST / "index.html")
