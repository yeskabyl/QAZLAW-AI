import assert from 'node:assert/strict'
import { afterEach, test } from 'node:test'
import { api, type Refusal, whenSignedOut } from '../lib/api.ts'

type Sent = { path: string; method: string; headers: Headers }

const realFetch = globalThis.fetch
const sent: Sent[] = []

function serverAnswers(...answers: (() => Response)[]) {
  globalThis.fetch = (path, request) => {
    sent.push({
      path: String(path),
      method: request?.method ?? 'GET',
      headers: new Headers(request?.headers),
    })
    const next = answers.shift()
    return next ? Promise.resolve(next()) : Promise.reject(new TypeError('Failed to fetch'))
  }
}

const json = (body: unknown, status = 200, headers = {}) => Response.json(body, { status, headers })
const refusal = (code: string, status: number, headers = {}) =>
  json({ error: { code, message: 'Invented' } }, status, headers)

afterEach(() => {
  globalThis.fetch = realFetch
  whenSignedOut(() => {})
  sent.length = 0
})

test('a deletion is a success, although the answer is empty and calls itself JSON', async () => {
  const headers = { 'content-type': 'application/json' }
  serverAnswers(() => new Response(null, { status: 204, headers }))
  assert.equal(await api.deleteTask('t1'), undefined)
})

test('every request that changes something carries the token of the session', async () => {
  serverAnswers(
    () => json({ email: 'someone@test.invalid', csrf_token: 'invented token', session_ends: '' }),
    () => json([]),
    () => json({ task_id: 't1' }, 202),
  )
  await api.me()
  await api.tasks()
  await api.ask({ text: 'An invented question', reply_language: 'eng' })
  assert.deepEqual(
    sent.map(request => [request.method, request.headers.get('x-csrf-token')]),
    [
      ['GET', null],
      ['GET', null],
      ['POST', 'invented token'],
    ],
  )
})

test('a refusal keeps its code and says how long to wait', async () => {
  serverAnswers(() => refusal('too_many_requests', 429, { 'retry-after': '7' }))
  await assert.rejects(api.tasks(), (error: Refusal) => {
    assert.deepEqual([error.code, error.waitSeconds], ['too_many_requests', 7])
    return true
  })
})

test('a lost connection and answers of the proxy in front of the API are understood too', async () => {
  serverAnswers(
    () => new Response('Bad Gateway', { status: 502 }),
    () => new Response('Too Many Requests', { status: 429 }),
    () => new Response('<html>Something else</html>', { status: 500 }),
  )
  await assert.rejects(api.tasks(), { code: 'offline' })
  await assert.rejects(api.tasks(), { code: 'too_many_requests', waitSeconds: 1 })
  await assert.rejects(api.tasks(), { code: 'internal' })
  await assert.rejects(api.tasks(), { code: 'offline' })
})

test('the page learns that the session is over', async () => {
  let isOver = false
  whenSignedOut(() => {
    isOver = true
  })
  serverAnswers(
    () => refusal('not_found', 404),
    () => refusal('not_signed_in', 401),
  )
  await assert.rejects(api.task('t1'), { code: 'not_found' })
  assert.equal(isOver, false)
  await assert.rejects(api.task('t1'), { code: 'not_signed_in' })
  assert.equal(isOver, true)
})
