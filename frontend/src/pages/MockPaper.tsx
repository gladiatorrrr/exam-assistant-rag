import { useState } from 'react'
import { SUBJECT_LABEL, api, type MockPaper as Paper, type Subject } from '../api'
import SubjectPicker from '../components/SubjectPicker'

// Mock paper page: an MU-pattern paper drawn from past questions, weighted by frequency.
export default function MockPaper() {
  const [subject, setSubject] = useState<Subject>('dbms')
  const [paper, setPaper] = useState<Paper | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  async function generate() {
    setLoading(true)
    setError('')
    try {
      setPaper(await api.mockPaper(subject))
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <section className="page">
      <h1>Mock paper</h1>
      <p className="muted">
        80 marks, 3 hours, MU pattern. Questions asked more often are more likely to appear. A
        practice paper, not a prediction.
      </p>
      <div className="row">
        <SubjectPicker value={subject} onChange={(s) => { setSubject(s); setPaper(null) }} />
        <button className="primary" onClick={generate} disabled={loading}>
          {loading ? 'Generating…' : paper ? 'Generate another' : 'Generate paper'}
        </button>
        {paper && <button onClick={() => window.print()}>Print</button>}
      </div>
      {error && <p className="error">{error}</p>}

      {paper && (
        <div className="card paper">
          <h2>
            {SUBJECT_LABEL[paper.subject]} — Mock paper <span className="muted small">(seed {paper.seed})</span>
          </h2>
          <p className="muted small">N.B. (1) Question 1 is compulsory. (2) Attempt any three of the remaining.</p>
          {paper.questions.map((q) => (
            <div key={q.q_no} className="paper-q">
              <h3>
                {q.q_no}. {q.q_no === 'Q1' ? 'Attempt any FOUR' : ''} <span className="muted">[20]</span>
              </h3>
              <ol type="a">
                {q.parts.map((p, i) => (
                  <li key={i}>
                    {p.text} <span className="muted">[{p.marks}]</span>
                    <span className="pill small">{p.times_asked > 1 ? `asked ${p.times_asked}×` : 'asked once'}</span>
                  </li>
                ))}
              </ol>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}
