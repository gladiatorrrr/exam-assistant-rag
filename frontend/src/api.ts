// Every call to the backend goes through this file. Components never call fetch()
// directly, so the URL scheme and error handling live in ONE place.
// The types mirror the JSON that src/api.py returns.

export type Subject = 'dbms' | 'aoa' | 'os'

export interface Question {
  id: string
  subject: Subject
  year: number
  session: 'may' | 'december'
  q_no: string
  marks: number
  text: string
  module: string | null
  topic: string | null
  subtopic: string | null
  type: string | null
  group_id: number | null
  // Present when the question came from the retrieval pipeline:
  vector_rank?: number | null
  keyword_rank?: number | null
  similarity?: number | null
  rrf?: number
  rerank_score?: number
}

export interface Filters {
  subject?: Subject
  year?: number
  session?: 'may' | 'december'
  module?: string
  qtype?: string
  marks?: number
}

export interface SearchResponse {
  query: string
  search_text: string
  filters: Filters
  parsed_filters: Filters
  candidates: number
  results: Question[]
  timings: Record<string, number>
}

export interface Meta {
  subjects: { code: Subject; name: string; modules: string[] }[]
  papers: { subject: Subject; year: number; session: string; questions: number }[]
  types: string[]
}

export interface ChatResponse {
  thread_id: string
  reply: string
  route: { route: string; metric?: string | null; subject?: string | null }
  tool: string | null
  sources: Question[]
}

export interface StatRow {
  name: string
  times_asked: number
  papers: number
  total_marks: number
  weightage_pct: number
  years: number[]
}

export interface RepeatedRow {
  group_id: number
  canonical_text: string
  times_asked: number
  module: string
  topic: string
  occurrences: string[]
}

export interface MockPaper {
  seed: number
  subject: Subject
  questions: {
    q_no: string
    parts: { text: string; marks: number; module: string; topic: string; times_asked: number }[]
  }[]
}

export interface PlanDay {
  day: number
  module: string
  weightage_pct: number | null
  topics: string[]
  practice: string[]
  hours: number
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...init?.headers },
  })
  if (!response.ok) {
    // FastAPI puts the reason in {"detail": ...}; show it instead of a bare status code.
    const body = await response.json().catch(() => ({}))
    const detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    throw new Error(detail || `Request failed (${response.status})`)
  }
  return response.json() as Promise<T>
}

const post = <T,>(path: string, body: unknown) =>
  request<T>(path, { method: 'POST', body: JSON.stringify(body) })

export const api = {
  meta: () => request<Meta>('/meta'),
  search: (body: { query: string; k?: number; rerank?: boolean; auto_filters?: boolean } & Filters) =>
    post<SearchResponse>('/search', body),
  chat: (message: string, thread_id: string | null) =>
    post<ChatResponse>('/chat', { message, thread_id }),
  stats: (subject: Subject, by: 'module' | 'topic' | 'subtopic') =>
    request<{ rows: StatRow[] }>(`/stats/${subject}?by=${by}`),
  repeated: (subject: Subject) => request<{ rows: RepeatedRow[] }>(`/repeated/${subject}`),
  mockPaper: (subject: Subject, seed?: number) =>
    request<MockPaper>(`/mock-paper/${subject}${seed !== undefined ? `?seed=${seed}` : ''}`),
  studyPlan: (subject: Subject, days: number, hours: number) =>
    post<{ days: PlanDay[] }>('/study-plan', { subject, days, hours }),
}

export const SUBJECT_LABEL: Record<Subject, string> = {
  dbms: 'DBMS',
  aoa: 'AOA',
  os: 'OS',
}

export const sessionLabel = (s: string) => (s === 'december' ? 'Dec' : 'May')
