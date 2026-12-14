import { useEffect, useRef, useState, type FormEvent } from 'react'
import Markdown from 'react-markdown'
import { api, type ChatResponse } from '../api'
import QuestionCard from '../components/QuestionCard'

interface Message {
  role: 'user' | 'assistant'
  text: string
  meta?: Pick<ChatResponse, 'route' | 'tool' | 'sources'>
}

const STARTERS = [
  'Which DBMS module carries the most marks?',
  'Most repeated OS questions',
  'Show 10 mark numericals on disk scheduling',
  'Explain two phase locking for 5 marks',
]

// Chat page: talks to the LangGraph agent. The server keeps the conversation
// memory; we only keep its thread_id so follow-ups ("and for OS?") make sense.
export default function Chat() {
  const [messages, setMessages] = useState<Message[]>([])
  const [threadId, setThreadId] = useState<string | null>(null)
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const bottom = useRef<HTMLDivElement>(null)

  useEffect(() => bottom.current?.scrollIntoView({ behavior: 'smooth' }), [messages, loading])

  async function send(text: string) {
    if (!text.trim() || loading) return
    setInput('')
    setMessages((m) => [...m, { role: 'user', text }])
    setLoading(true)
    try {
      const res = await api.chat(text, threadId)
      setThreadId(res.thread_id)
      setMessages((m) => [...m, { role: 'assistant', text: res.reply, meta: res }])
    } catch (e) {
      setMessages((m) => [...m, { role: 'assistant', text: `⚠️ ${(e as Error).message}` }])
    } finally {
      setLoading(false)
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    send(input)
  }

  return (
    <section className="page chat">
      <div className="chat-head">
        <h1>Ask</h1>
        {messages.length > 0 && (
          <button onClick={() => { setMessages([]); setThreadId(null) }}>New conversation</button>
        )}
      </div>

      <div className="messages">
        {messages.length === 0 && (
          <div className="welcome">
            <p>
              Ask about topic weightage, repeated questions, specific past questions, or get a
              mark-sized model answer.
            </p>
            <div className="examples">
              {STARTERS.map((s) => <button key={s} className="chip" onClick={() => send(s)}>{s}</button>)}
            </div>
          </div>
        )}
        {messages.map((m, i) => (
          <div key={i} className={`msg ${m.role}`}>
            <div className="bubble">
              {m.role === 'assistant' ? <Markdown>{m.text}</Markdown> : m.text}
            </div>
            {m.meta && (
              <div className="msg-meta muted">
                route: {m.meta.route.route}
                {m.meta.route.metric ? ` · ${m.meta.route.metric}` : ''}
                {m.meta.tool ? ` · ${m.meta.tool}` : ''}
              </div>
            )}
            {m.meta && m.meta.sources.length > 0 && (
              <details className="sources">
                <summary>{m.meta.sources.length} source questions</summary>
                {m.meta.sources.map((q) => <QuestionCard key={q.id} q={q} />)}
              </details>
            )}
          </div>
        ))}
        {loading && <div className="msg assistant"><div className="bubble typing">Thinking…</div></div>}
        <div ref={bottom} />
      </div>

      <form className="composer" onSubmit={submit}>
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask about DBMS, AOA or OS past papers…"
          aria-label="Message"
        />
        <button className="primary" disabled={loading || !input.trim()}>Send</button>
      </form>
    </section>
  )
}
