import { useState } from 'react'
import { SUBJECT_LABEL, sessionLabel, type Question } from '../api'

// One past-paper question. Reused by Search (with scores) and Chat (sources).
export default function QuestionCard({ q, showScores = false }: { q: Question; showScores?: boolean }) {
  const [open, setOpen] = useState(false)
  const long = q.text.length > 320
  const text = open || !long ? q.text : q.text.slice(0, 320) + '…'

  return (
    <article className="qcard">
      <header className="qcard-head">
        <span className={`pill subject-${q.subject}`}>{SUBJECT_LABEL[q.subject]}</span>
        <strong>
          {sessionLabel(q.session)} {q.year} · {q.q_no}
        </strong>
        <span className="muted">{q.marks} marks</span>
        {q.type && <span className="pill">{q.type}</span>}
        {showScores && q.rerank_score !== undefined && (
          <span className="score" title="Reranker relevance (0–1)">
            <span className="score-track">
              <span className="score-bar" style={{ width: `${Math.round(q.rerank_score * 100)}%` }} />
            </span>
            <span className="score-text">{q.rerank_score.toFixed(2)}</span>
          </span>
        )}
      </header>
      <p className="qtext">{text}</p>
      {long && (
        <button className="link" onClick={() => setOpen(!open)}>
          {open ? 'Show less' : 'Show full question'}
        </button>
      )}
      <footer className="qcard-foot muted">
        {q.topic}
        {q.module && <> · {q.module}</>}
        {showScores && (
          <span className="ranks">
            vector #{q.vector_rank ?? '–'} · keyword #{q.keyword_rank ?? '–'}
          </span>
        )}
      </footer>
    </article>
  )
}
