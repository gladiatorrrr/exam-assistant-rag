"""Database + embedding helpers shared by the loading scripts and the tools."""
import os
from functools import lru_cache

import psycopg
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row

from llm import PROJECT_ROOT  # importing llm also loads .env

SCHEMA_FILE = PROJECT_ROOT / "sql" / "schema.sql"
# Where fastembed keeps downloaded models. Its default is /tmp, which is wiped on
# reboot (= 1.5 GB re-download). Docker sets its own path via the same variable.
os.environ.setdefault("FASTEMBED_CACHE_PATH", str(PROJECT_ROOT / ".cache" / "fastembed"))
EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"  # small, good, 384 dimensions, runs on CPU


def connect():
    """Open a connection. Rows come back as dicts; vectors as numpy arrays."""
    conn = psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)
    register_vector(conn)  # teach psycopg about the VECTOR type
    return conn


def apply_schema():
    """Create the extension, tables and indexes (safe to run repeatedly)."""
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        conn.execute(SCHEMA_FILE.read_text())


@lru_cache(maxsize=1)
def embedder():
    """Load the embedding model once (first call downloads ~130 MB, then it's cached)."""
    from fastembed import TextEmbedding
    return TextEmbedding(EMBEDDING_MODEL)


def embed_passages(texts):
    """Embed stored documents (the questions)."""
    return list(embedder().embed(list(texts)))


def embed_query(text):
    """Embed a search query. bge models add a short instruction to queries,
    which fastembed's query_embed does for us."""
    return next(iter(embedder().query_embed(text)))
