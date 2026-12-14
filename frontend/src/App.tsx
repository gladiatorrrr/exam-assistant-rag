import { useEffect, useState } from 'react'
import { api, type Meta } from './api'
import Chat from './pages/Chat'
import Insights from './pages/Insights'
import MockPaper from './pages/MockPaper'
import Search from './pages/Search'
import StudyPlan from './pages/StudyPlan'

const PAGES = {
  chat: 'Ask',
  search: 'Search',
  insights: 'Insights',
  mock: 'Mock paper',
  plan: 'Study plan',
} as const
type PageKey = keyof typeof PAGES

// The page lives in the URL hash (#search), so refresh and the back button work
// without a router library.
const pageFromHash = (): PageKey => {
  const key = window.location.hash.slice(1).split('?')[0] // "#search?q=..." -> "search"
  return key in PAGES ? (key as PageKey) : 'chat'
}

export default function App() {
  const [page, setPage] = useState<PageKey>(pageFromHash)
  const [meta, setMeta] = useState<Meta | null>(null)
  const [offline, setOffline] = useState(false)

  useEffect(() => {
    const onHash = () => setPage(pageFromHash())
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  useEffect(() => {
    api.meta().then(setMeta).catch(() => setOffline(true))
  }, [])

  const total = meta?.papers.reduce((n, p) => n + p.questions, 0)

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">
          <span className="logo">MU</span>
          <div>
            <strong>Exam Assistant</strong>
            <span className="muted small">Sem 4 · DBMS · AOA · OS</span>
          </div>
        </div>
        <nav>
          {(Object.keys(PAGES) as PageKey[]).map((key) => (
            <a key={key} href={`#${key}`} className={page === key ? 'active' : ''}>
              {PAGES[key]}
            </a>
          ))}
        </nav>
        <p className="sidebar-foot muted small">
          {meta ? `${meta.papers.length} papers · ${total} questions` : offline ? 'API offline' : 'Connecting…'}
        </p>
      </aside>
      <main>
        {offline && (
          <p className="error">
            Can’t reach the API. Start it with <code>uvicorn api:app --app-dir src --port 8000</code>.
          </p>
        )}
        {page === 'chat' && <Chat />}
        {page === 'search' && <Search meta={meta} />}
        {page === 'insights' && <Insights />}
        {page === 'mock' && <MockPaper />}
        {page === 'plan' && <StudyPlan />}
      </main>
    </div>
  )
}
