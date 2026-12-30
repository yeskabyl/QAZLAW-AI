/**
 * Records ended tasks of a running platform for the demo, exactly as the API gives them:
 *
 *   node scripts/record.ts explained|found TASK_ID...
 *
 * QAZLAW_ADDRESS, QAZLAW_EMAIL and QAZLAW_PASSWORD say where and as whom. The folder `demo` is public, so record
 * only tasks with invented facts.
 */
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileOf, type RecordedTasks } from '../lib/demo.ts'
import type { OwnedTask, StoredDocument, TaskView, Trace } from '../lib/schema.ts'

const ADDRESS = process.env.QAZLAW_ADDRESS ?? 'http://127.0.0.1:8000'
const FOLDER = 'demo'
const headers: Record<string, string> = { 'Content-Type': 'application/json' }

async function ask(path: string, request: RequestInit = {}): Promise<Response> {
  const answer = await fetch(`${ADDRESS}/api/v1/${path}`, { ...request, headers })
  if (!answer.ok) throw new Error(`${path}: ${answer.status} ${await answer.text()}`)
  return answer
}

function save(name: string, text: string) {
  const file = join(FOLDER, name)
  mkdirSync(dirname(file), { recursive: true })
  writeFileSync(file, text)
}

async function record<T>(path: string): Promise<T> {
  const text = await (await ask(path)).text()
  save(`${fileOf(path)}.json`, text)
  return JSON.parse(text) as T
}

const recordText = async (path: string) => save(fileOf(path), await (await ask(path)).text())

function recorded<T>(name: string, otherwise: T): T {
  try {
    return JSON.parse(readFileSync(join(FOLDER, name), 'utf8')) as T
  } catch {
    return otherwise // the first recording
  }
}

async function recordTask(id: string) {
  const task = await record<TaskView>(`tasks/${id}`)
  if (!task.report_id) throw new Error(`Task ${id} has no report`)
  await record(`reports/${task.report_id}`)
  await recordText(`reports/${task.report_id}/markdown`)
  if (task.document_id) await record(`documents/${task.document_id}`)
  const { spans } = await record<Trace>(`tasks/${id}/trace`)
  const refs = new Set(spans.flatMap(span => [span.input_ref, span.output_ref]).filter(ref => ref != null))
  for (const ref of refs) await recordText(`tasks/${id}/contents/${ref}`)
}

const [group, ...ids] = process.argv.slice(2)
if (group !== 'explained' && group !== 'found') throw new Error('Say "explained" or "found" first')

const signedIn = await ask('auth/login', {
  method: 'POST',
  body: JSON.stringify({ email: process.env.QAZLAW_EMAIL, password: process.env.QAZLAW_PASSWORD }),
})
headers.Cookie = signedIn.headers
  .getSetCookie()
  .map(cookie => cookie.split(';')[0])
  .join('; ')

for (const id of ids) await recordTask(id)
for (const path of ['status', 'laws?language=rus', 'laws?language=kaz']) await record(path)

const all = (await (await ask('tasks')).json()) as OwnedTask[]
const examples = recorded<RecordedTasks>('examples.json', { explained: [], found: [] })
examples[group] = ids.flatMap(id => all.filter(task => task.task_id === id))
save('examples.json', JSON.stringify(examples))

const used = new Set(
  [...examples.explained, ...examples.found].flatMap(task => task.request.document_ids ?? []),
)
const known = [
  ...recorded<StoredDocument[]>('documents.json', []),
  ...((await (await ask('documents')).json()) as StoredDocument[]),
]
const documents = new Map(
  known.filter(item => used.has(item.document_id)).map(item => [item.document_id, item]),
)
save('documents.json', JSON.stringify([...documents.values()]))
