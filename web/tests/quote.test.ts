import assert from 'node:assert/strict'
import { test } from 'node:test'
import { around } from '../lib/quote.ts'
import cases from './quotes.json' with { type: 'json' }

test('every quote that the server accepts is found, and nothing of the article gets lost', () => {
  for (const [text, quote] of cases.found as [string, string][]) {
    const parts = around(text, quote)
    assert.ok(parts, quote)
    assert.equal(parts.join(''), text.normalize('NFC'))
    assert.ok(parts[1].length > 0 && parts[1].length < text.length)
  }
})

test('a quote with other words, letters or case is not found', () => {
  for (const [text, quote] of cases.missing as [string, string][]) {
    assert.equal(around(text, quote), null, quote)
  }
})

test('the mark ends where the quote ends', () => {
  assert.deepEqual(around('Один. Слова «в  срок» значат время. Три.', 'Слова "в срок" значат'), [
    'Один. ',
    'Слова «в  срок» значат',
    ' время. Три.',
  ])
})
