import { addressOf, IS_DEMO, type RecordedTasks } from './demo.ts'
import type {
  AccountView,
  ApprovalView,
  ErrorCode,
  ErrorView,
  Language,
  NewestEdition,
  OwnedTask,
  PlatformStatus,
  Question,
  ReportView,
  Review,
  Started,
  StoredDocument,
  TaskView,
  Trace,
} from './schema'

export type Trouble = ErrorCode | 'offline'

/** The server, or the way to it, said no. The page translates `code`. */
export class Refusal extends Error {
  readonly code: Trouble
  readonly waitSeconds: number

  constructor(code: Trouble, message = '', waitSeconds = 0) {
    super(message)
    this.code = code
    this.waitSeconds = waitSeconds
  }
}

export function refusalFrom(error: unknown): Refusal {
  return error instanceof Refusal ? error : new Refusal('internal', String(error))
}

/** What an answer means that did not come from the API, but from a proxy or from the server of the demo. */
function byStatus(status: number): Trouble {
  if (status === 429) return 'too_many_requests'
  if (status === 404) return 'not_found'
  return status === 502 || status === 503 || status === 504 ? 'offline' : 'internal'
}

let token = '' // has to come back with every request that changes something
let signedOut = () => {}

export function whenSignedOut(act: () => void) {
  signedOut = act
}

async function call<T>(method: string, path: string, body?: object): Promise<T> {
  const headers: Record<string, string> = method === 'GET' ? {} : { 'X-CSRF-Token': token }
  const request: RequestInit = { method, headers }
  if (body instanceof FormData) {
    request.body = body
  } else if (body) {
    headers['Content-Type'] = 'application/json'
    request.body = JSON.stringify(body)
  }
  let answer: Response
  try {
    answer = await fetch(IS_DEMO ? `${addressOf(path)}.json` : addressOf(path), request)
  } catch {
    throw new Refusal('offline')
  }
  if (answer.ok) {
    const text = await answer.text() // empty after a deletion, although it says that it is JSON
    return (text ? JSON.parse(text) : undefined) as T
  }
  const problem = await answer.json().then(
    (view: ErrorView) => view.error,
    () => null,
  )
  if (problem?.code === 'not_signed_in') signedOut()
  throw new Refusal(
    problem?.code ?? byStatus(answer.status),
    problem?.message ?? '',
    Number(answer.headers.get('retry-after') ?? 1),
  )
}

function remember(account: AccountView): AccountView {
  token = account.csrf_token
  return account
}

function form(file: File, language: Language): FormData {
  const data = new FormData()
  data.append('file', file)
  data.append('language', language)
  return data
}

export const api = {
  me: () => call<AccountView>('GET', 'auth/me').then(remember),
  signIn: (email: string, password: string) =>
    call<AccountView>('POST', 'auth/login', { email, password }).then(remember),
  signOut: () => call<void>('POST', 'auth/logout'),
  status: () => call<PlatformStatus>('GET', 'status'),
  laws: (language: 'rus' | 'kaz') => call<NewestEdition[]>('GET', `laws?language=${language}`),

  ask: (question: Question) => call<Started>('POST', 'chat', question),
  tasks: () => call<OwnedTask[]>('GET', 'tasks'),
  examples: () => call<RecordedTasks>('GET', 'examples'), // exists only in the demo
  task: (id: string) => call<TaskView>('GET', `tasks/${id}`),
  stop: (id: string) => call<void>('POST', `tasks/${id}/cancel`),
  deleteTask: (id: string) => call<void>('DELETE', `tasks/${id}`),
  trace: (id: string) => call<Trace>('GET', `tasks/${id}/trace`),
  content: (id: string, ref: string) =>
    fetch(addressOf(`tasks/${id}/contents/${ref}`)).then(answer => {
      if (!answer.ok) throw new Refusal('not_found')
      return answer.text()
    }),
  report: (id: string) => call<ReportView>('GET', `reports/${id}`),
  approval: (id: string) => call<ApprovalView>('GET', `approvals/${id}`),
  decide: (id: string, approved: boolean) => call<void>('POST', `approvals/${id}`, { approved }),

  documents: () => call<StoredDocument[]>('GET', 'documents'),
  document: (id: string) => call<StoredDocument>('GET', `documents/${id}`),
  upload: (file: File, language: Language) =>
    call<StoredDocument>('POST', 'documents/upload', form(file, language)),
  deleteDocument: (id: string) => call<void>('DELETE', `documents/${id}`),
  review: (id: string, review: Review) => call<Started>('POST', `documents/${id}/analyze`, review),
}
