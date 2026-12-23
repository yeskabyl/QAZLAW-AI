import assert from 'node:assert/strict'
import { test } from 'node:test'
import { day, duration, fill, kilobytes, moment, seconds, today } from '../lib/format.ts'

test('a calendar day does not move with the time zone of the reader', () => {
  const before = process.env.TZ
  for (const zone of ['Pacific/Honolulu', 'Asia/Almaty', 'Pacific/Auckland']) {
    process.env.TZ = zone
    assert.equal(day('2026-12-23', 'eng'), '23 December 2026')
  }
  process.env.TZ = before
  assert.match(day('2026-12-23', 'rus'), /^23 декабря 2026/)
  assert.equal(day('2026-12-23', 'kaz'), '2026 жылғы 23 желтоқсан')
})

test('Kazakh dates do not depend on what the browser knows', () => {
  assert.equal(moment('2026-01-05T06:07:00', 'kaz'), '2026 ж. 5 қаңтар, 06:07')
})

test('today is the day in Kazakhstan', () => {
  assert.equal(today(Date.parse('2026-12-22T18:59:59Z')), '2026-12-22')
  assert.equal(today(Date.parse('2026-12-22T19:00:00Z')), '2026-12-23')
})

test('durations are short, and a clock that runs behind gives no negative ones', () => {
  assert.equal(duration(2.14, 'eng'), '2.1 s')
  assert.equal(duration(59.4, 'eng'), '59 s')
  assert.equal(duration(59.6, 'eng'), '1 min 0 s')
  assert.equal(duration(79, 'rus'), '1 мин 19 с')
  assert.equal(seconds('2026-12-23T01:00:05Z', '2026-12-23T01:00:00Z'), 0)
})

test('values are put into their places, and an unknown place stays visible', () => {
  assert.equal(fill('{a} of {b}, {a}', { a: 1, b: 'two' }), '1 of two, 1')
  assert.equal(fill('{missing}', {}), '{missing}')
  assert.equal(kilobytes(38_877, 'eng'), '38 KB')
  assert.equal(kilobytes(1, 'eng'), '1 KB')
})
