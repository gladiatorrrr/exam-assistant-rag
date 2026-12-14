import { useEffect, useState } from 'react'
import { api, type RepeatedRow, type StatRow, type Subject } from '../api'
import SubjectPicker from '../components/SubjectPicker'

// Insights page: exact numbers from SQL (no LLM), as bars + the most repeated questions.
export default function Insights() {
  const [subject, setSubject] = useState<Subject>('dbms')
  const [by, setBy] = useState<'module' | 'topic'>('module')
  const [stats, setStats] = useState<StatRow[]>([])
  const [repeated, setRepeated] = useState<RepeatedRow[]>([])
  const [error, setError] = useState('')

  useEffect(() => {
    api.stats(subject, by)
      .then((r) => { setStats(r.rows); setError('') })
      .catch((e) => setError(e.message))
  }, [subject, by])

  useEffect(() => {
    api.repeated(subject).then((r) => setRepeated(r.rows)).catch((e) => setError(e.message))
  }, [subject])

  const max = Math.max(1, ...stats.map((s) => s.weightage_pct))

  return (
    <section className="page">
      <h1>Insights</h1>
      <p className="muted">Exact counts from the database. Weightage = share of all marks in past papers.</p>
      <div className="row">
        <SubjectPicker value={subject} onChange={setSubject} />
        <div className="segmented">
          {(['module', 'topic'] as const).map((b) => (
            <button key={b} className={by === b ? 'active' : ''} onClick={() => setBy(b)}>
              By {b}
            </button>
          ))}
        </div>
      </div>
      {error && <p className="error">{error}</p>}

      <div className="card">
        <h2>Weightage by {by}</h2>
        <ul className="bars">
          {stats.map((s) => (
            <li key={s.name}>
              <span className="bar-label" title={s.name}>{s.name}</span>
              <span className="bar-track">
                <span className="bar-fill" style={{ width: `${(s.weightage_pct / max) * 100}%` }} />
              </span>
              <span className="bar-value">
                {s.weightage_pct}% <span className="muted">· {s.times_asked} qs · {s.total_marks} marks</span>
              </span>
            </li>
          ))}
        </ul>
      </div>

      <div className="card">
        <h2>Most repeated questions</h2>
        {repeated.length === 0 && <p className="muted">No question appears in more than one paper yet.</p>}
        <ol className="repeated">
          {repeated.map((r) => (
            <li key={r.group_id}>
              <span className="count">{r.times_asked}×</span>
              <div>
                <p>{r.canonical_text}</p>
                <p className="muted small">
                  {r.topic} · {r.occurrences.join(' · ')}
                </p>
              </div>
            </li>
          ))}
        </ol>
      </div>
    </section>
  )
}
