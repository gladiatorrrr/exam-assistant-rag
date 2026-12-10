-- Schema for the MU exam assistant. Safe to run many times (IF NOT EXISTS).

CREATE EXTENSION IF NOT EXISTS vector;   -- pgvector: adds the VECTOR column type

-- One row per "unique" question. Repeats across papers point here.
CREATE TABLE IF NOT EXISTS question_groups (
    id             SERIAL PRIMARY KEY,
    subject        TEXT NOT NULL,
    canonical_text TEXT NOT NULL          -- the representative wording of the group
);

-- One row per sub-question per paper: EVERY occurrence is kept.
CREATE TABLE IF NOT EXISTS questions (
    id                TEXT PRIMARY KEY,   -- e.g. dbms_2024_may_Q3a
    subject           TEXT NOT NULL,
    year              INT  NOT NULL,
    session           TEXT NOT NULL CHECK (session IN ('may', 'december')),
    q_no              TEXT NOT NULL,
    marks             REAL NOT NULL CHECK (marks > 0),
    marks_inferred    BOOLEAN NOT NULL DEFAULT FALSE,
    is_or_option      BOOLEAN NOT NULL DEFAULT FALSE,
    group_instruction TEXT,
    has_diagram       BOOLEAN NOT NULL DEFAULT FALSE,
    text              TEXT NOT NULL,
    module            TEXT,
    topic             TEXT,
    subtopic          TEXT,
    type              TEXT CHECK (type IN ('theory', 'numerical', 'diagram', 'compare')),
    source_file       TEXT,
    page              INT,
    group_id          INT REFERENCES question_groups(id) ON DELETE SET NULL,
    embedding         VECTOR(384),        -- 384 numbers from BAAI/bge-small-en-v1.5
    -- Full-text search column, kept up to date automatically by Postgres:
    tsv               TSVECTOR GENERATED ALWAYS AS (
                          to_tsvector('english',
                              coalesce(text, '') || ' ' || coalesce(topic, '') || ' ' ||
                              coalesce(subtopic, ''))
                      ) STORED
);

CREATE INDEX IF NOT EXISTS questions_subject_idx ON questions (subject);
CREATE INDEX IF NOT EXISTS questions_module_idx  ON questions (subject, module);
CREATE INDEX IF NOT EXISTS questions_group_idx   ON questions (group_id);
CREATE INDEX IF NOT EXISTS questions_tsv_idx     ON questions USING GIN (tsv);
CREATE INDEX IF NOT EXISTS questions_embedding_idx
    ON questions USING hnsw (embedding vector_cosine_ops);
