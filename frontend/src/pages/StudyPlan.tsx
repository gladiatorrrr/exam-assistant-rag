import { useState, type FormEvent } from 'react'
import { api, type PlanDay, type Subject } from '../api'
import SubjectPicker from '../components/SubjectPicker'

// Study plan page: days are shared out by each module's weightage in past papers.
export default function StudyPlan() {
  const [subject, setSubject] = useState<Subject>('dbms')
  const [days, setDays] = useState(10)
  const [hours, setHours] = useState(3)
  const [plan, setPlan] = useState<PlanDay[] | null>(null)
  const [error, setError] = useState('')

  async function submit(e: FormEvent) {
    e.preventDefault()
    setError('')
    try {
      setPlan((await api.studyPlan(subject, days, hours)).days)
    } catch (err) {
      setError((err as Error).message)
    }
  }

  return (
    <section className="page">
      <h1>Study plan</h1>
      <p className="muted">Heavier modules (by past marks) get more days. The last days are for a mock paper and revision.</p>
      <form className="row" onSubmit={submit}>
        <SubjectPicker value={subject} onChange={(s) => { setSubject(s); setPlan(null) }} />
        <label className="field">
          Days left
          <input type="number" min={1} max={60} value={days} onChange={(e) => setDays(Number(e.target.value))} />
        </label>
        <label className="field">
          Hours / day
          <input type="number" min={1} max={16} value={hours} onChange={(e) => setHours(Number(e.target.value))} />
        </label>
        <button className="primary">Make plan</button>
      </form>
      {error && <p className="error">{error}</p>}

      {plan && (
        <div className="plan">
          {plan.map((d) => (
            <div key={d.day} className="card day">
              <div className="day-head">
                <span className="day-no">Day {d.day}</span>
                <strong>{d.module}</strong>
                {d.weightage_pct !== null && <span className="muted small">{d.weightage_pct}% of past marks</span>}
                <span className="muted small">{d.hours}h</span>
              </div>
              <ul>{d.topics.map((t) => <li key={t}>{t}</li>)}</ul>
              {d.practice.length > 0 && (
                <>
                  <p className="small"><strong>Practise:</strong></p>
                  <ul className="small">{d.practice.map((p) => <li key={p}>{p}</li>)}</ul>
                </>
              )}
            </div>
          ))}
        </div>
      )}
    </section>
  )
}
