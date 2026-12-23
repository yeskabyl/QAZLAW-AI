import assert from 'node:assert/strict'
import { test } from 'node:test'
import { basisOf, clauseLabel, homesOf, leftOut, statementsBehind } from '../lib/report.ts'
import type { ReportView, StatementView } from '../lib/schema.ts'
import { WORDS } from '../lib/words.ts'

const statement = (claim_id: string, ...builds_on: string[]) => ({ claim_id, builds_on })
const finding = (finding_id: string, ...claim_ids: string[]) => ({ finding_id, claim_ids })
const section = (kind: string, ...blocks: { claim_ids: string[]; finding_ids: string[] }[]) => ({
  kind,
  blocks,
})
const block = (claim_ids: string[], finding_ids: string[] = []) => ({ claim_ids, finding_ids })
const report = (parts: object) => parts as unknown as ReportView

test('behind a conclusion stand the rules that it builds on, each of them once', () => {
  const made = report({ statements: [statement('c1'), statement('c2', 'c1'), statement('c3', 'c2', 'c1')] })
  assert.deepEqual(
    statementsBehind(['c3', 'c1', 'unknown'], made).map(item => item.claim_id),
    ['c3', 'c1', 'c2'],
  )
})

test('a checked statement stands beside a text that does not say it, and no quote stands there twice', () => {
  const quote = { source: 1, text: 'three months' }
  const [rule, reading] = [
    { claim_id: 'c1', text: 'At most three months.', quotes: [quote] },
    { claim_id: 'c2', text: 'The clause is too long.', quotes: [quote] },
  ] as unknown as [StatementView, StatementView]
  const shown = (text: string) =>
    basisOf([rule, reading], text).map(item => [item.statement.claim_id, item.isSaid, item.quotes.length])
  assert.deepEqual(shown('APPROVED'), [
    ['c1', false, 1],
    ['c2', false, 0],
  ])
  assert.deepEqual(shown('At most three months. The clause is too long.'), [['c1', true, 1]])
})

test('a finding is shown in full once, and where the risks are if it is named there', () => {
  const answer = block([], ['f1', 'f2'])
  const risks = block([], ['f2'])
  const homes = homesOf(report({ sections: [section('answer', answer), section('risks', risks)] }))
  assert.equal(homes.get('f1'), answer)
  assert.equal(homes.get('f2'), risks)
})

test('what the author of the text left out stays visible', () => {
  const made = report({
    sections: [section('answer', block(['c2'], ['f1']))],
    findings: [finding('f1', 'c3'), finding('f2', 'c4')],
    statements: [statement('c1'), statement('c2', 'c1'), statement('c3'), statement('c4'), statement('c5')],
  })
  const { findings, statements } = leftOut(made)
  assert.deepEqual(
    findings.map(item => item.finding_id),
    ['f2'],
  )
  assert.deepEqual(
    statements.map(item => item.claim_id),
    ['c5'],
  )
})

test('only a numbered clause is called by its number', () => {
  assert.equal(clauseLabel('1.2', WORDS.eng), 'Clause 1.2')
  assert.equal(clauseLabel('fragment 1', WORDS.eng), 'fragment 1')
})
