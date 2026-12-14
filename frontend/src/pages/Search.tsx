import { useEffect, useState, type FormEvent } from 'react'
import { api, type Meta, type SearchResponse, type Subject } from '../api'
import QuestionCard from '../components/QuestionCard'

const EXAMPLES = [
  '10 mark numericals on page replacement',
  '2024 deadlock questions in DBMS',
  'Dijkstra vs Bellman Ford',
  'B+ tree indexing',
]

// Search page: shows the whole retrieval pipeline, not just the results, so you can
// see which filters were detected and why each question ranked where it did.
export default function Search({ meta }: { meta: Meta | null }) {
  // A search can be shared as a link: #search?q=deadlock
  const linked = new URLSearchParams(window.location.hash.split('?')[1] ?? '').get('q') ?? ''
  const [query, setQuery] = useState(linked)
  const [subject, setSubject] = useState<Subject | ''>('')
  const [year, setYear] = useState('')
  const [session, setSession] = useState('')
  const [qtype, setQtype] = useState('')
  const [module, setModule] = useState('')
  const [rerank, setRerank] = useState(true)
  const [autoFilters, setAutoFilters] = useState(true)
  const [data, setData] = useState<SearchResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const years = [...new Set(meta?.papers.map((p) => p.year))].sort()
  const modules = meta?.subjects.find((s) => s.code === subject)?.modules ?? []

  async function run(q: string) {
    if (!q.trim()) return
    setLoading(true)
    setError('')
    window.history.replaceState(null, '', `#search?q=${encodeURIComponent(q)}`)
    try {
      setData(
        await api.search({
          query: q,
          subject: subject || undefined,
          year: year ? Number(year) : undefined,
          session: (session || undefined) as 'may' | 'december' | undefined,
          qtype: qtype || undefined,
          module: module || undefined,
          rerank,
          auto_filters: autoFilters,
          k: 10,
        }),
      )
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    run(query)
  }

  // Run a search that arrived in the URL, once on load. Deliberately runs only on
  // mount (empty dependency list), so the linter rules about effects are switched off here.
  useEffect(() => {
    // oxlint-disable-next-line react/set-state-in-effect
    if (linked) run(linked)
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  return (
    <section className="page">
      <h1>Search past questions</h1>
      <p className="muted">
        Type naturally. Years, sessions, marks, modules and “numericals” are read as filters.
      </p>

      <form className="searchbar" onSubmit={submit}>
        <input
          autoFocus
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="e.g. 10 mark numericals on page replacement"
          aria-label="Search query"
        />
        <button className="primary" disabled={loading}>
          {loading ? 'Searching…' : 'Search'}
        </button>
      </form>

      <div className="filters">
        <select value={subject} onChange={(e) => { setSubject(e.target.value as Subject | ''); setModule('') }} aria-label="Subject">
          <option value="">All subjects</option>
          {meta?.subjects.map((s) => <option key={s.code} value={s.code}>{s.name}</option>)}
        </select>
        <select value={module} onChange={(e) => setModule(e.target.value)} disabled={!subject} aria-label="Module">
          <option value="">All modules</option>
          {modules.map((m) => <option key={m} value={m}>{m}</option>)}
        </select>
        <select value={year} onChange={(e) => setYear(e.target.value)} aria-label="Year">
          <option value="">Any year</option>
          {years.map((y) => <option key={y} value={y}>{y}</option>)}
        </select>
        <select value={session} onChange={(e) => setSession(e.target.value)} aria-label="Session">
          <option value="">Any session</option>
          <option value="may">May</option>
          <option value="december">December</option>
        </select>
        <select value={qtype} onChange={(e) => setQtype(e.target.value)} aria-label="Question type">
          <option value="">Any type</option>
          {meta?.types.map((t) => <option key={t} value={t}>{t}</option>)}
        </select>
        <label className="toggle">
          <input type="checkbox" checked={autoFilters} onChange={(e) => setAutoFilters(e.target.checked)} />
          Read filters from query
        </label>
        <label className="toggle">
          <input type="checkbox" checked={rerank} onChange={(e) => setRerank(e.target.checked)} />
          Rerank
        </label>
      </div>

      {!data && !loading && (
        <div className="examples">
          Try:{' '}
          {EXAMPLES.map((ex) => (
            <button key={ex} className="chip" onClick={() => { setQuery(ex); run(ex) }}>{ex}</button>
          ))}
        </div>
      )}

      {error && <p className="error">{error}</p>}

      {data && (
        <>
          <div className="pipeline">
            <span>
              Searched for <strong>“{data.search_text}”</strong>
            </span>
            {Object.entries(data.filters).map(([k, v]) => (
              <span key={k} className="chip static" title={k in data.parsed_filters ? 'read from your query' : 'from the filter menus'}>
                {k}: {String(v)} {k in data.parsed_filters && '✦'}
              </span>
            ))}
            <span className="muted">
              {data.candidates} candidates → {data.results.length} shown ·{' '}
              {Object.entries(data.timings).map(([k, v]) => `${k.replace('_ms', '')} ${Math.round(v)} ms`).join(' · ')}
            </span>
          </div>
          {data.results.length === 0 ? (
            <p className="empty">
              No past question matches this closely. It may never have been asked. Try broader words or remove a filter.
            </p>
          ) : (
            <div className="results">
              {data.results.map((q) => <QuestionCard key={q.id} q={q} showScores />)}
            </div>
          )}
        </>
      )}
    </section>
  )
}
