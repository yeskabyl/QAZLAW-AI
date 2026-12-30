import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { test } from 'node:test'
import { addressOf, IS_DEMO, type RecordedTasks } from '../lib/demo.ts'
import type { StoredDocument, TaskView, Trace } from '../lib/schema.ts'

const read = <T>(name: string) => JSON.parse(readFileSync(join('demo', name), 'utf8')) as T
const exists = (name: string) => assert.ok(existsSync(join('demo', name)), `demo/${name} is missing`)

test('only a build that asks for the demo reads recorded answers', async () => {
  assert.equal(IS_DEMO, false)
  assert.equal(addressOf('laws?language=rus'), '/api/v1/laws?language=rus')

  process.env.NEXT_PUBLIC_DEMO = '1'
  process.env.NEXT_PUBLIC_BASE_PATH = '/some-repository'
  const again = '../lib/demo.ts?built-as-demo' // another address, so that the module runs once more
  const demo = (await import(again)) as typeof import('../lib/demo.ts')
  assert.equal(demo.IS_DEMO, true)
  assert.equal(demo.addressOf('laws?language=rus'), '/some-repository/demo/laws-language-rus')
})

test('whatever a visitor of the demo can open was recorded', () => {
  const examples = read<RecordedTasks>('examples.json')
  const documents = read<StoredDocument[]>('documents.json').map(item => item.document_id)
  const tasks = [...examples.explained, ...examples.found]
  assert.ok(examples.explained.length > 0 && examples.found.length > 0)
  for (const { task_id, request } of tasks) {
    const task = read<TaskView>(`tasks/${task_id}.json`)
    assert.match(task.status, /^(completed|partial)$/)
    exists(`reports/${task.report_id}.json`)
    exists(`reports/${task.report_id}/markdown`)
    for (const id of request.document_ids ?? []) {
      assert.ok(documents.includes(id))
      exists(`documents/${id}.json`)
    }
    for (const { input_ref, output_ref } of read<Trace>(`tasks/${task_id}/trace.json`).spans) {
      for (const ref of [input_ref, output_ref]) if (ref) exists(`tasks/${task_id}/contents/${ref}`)
    }
  }
  for (const name of ['status', 'laws-language-rus', 'laws-language-kaz']) exists(`${name}.json`)
})
