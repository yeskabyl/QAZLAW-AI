import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  basisOf,
  clauseLabel,
  hasWarning,
  homesOf,
  layoutOf,
  leftOut,
  SHORT,
  statementsBehind,
} from '../lib/report.ts'
import type { ReportView, SourceView, StatementView } from '../lib/schema.ts'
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

test('an article of another edition is never shown without a warning', () => {
  const source = (currency: string, changed: boolean) => hasWarning({ currency, changed } as SourceView)
  assert.equal(source('in_force', false), false)
  assert.equal(source('in_force', true), true)
  for (const currency of ['not_in_force', 'unconfirmed']) assert.equal(source(currency, false), true)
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

const LONG = 'x'.repeat(SHORT)
const rule = (claim_id: string, source: number, text = LONG) => ({
  ...statement(claim_id),
  text: `rule ${claim_id}`,
  quotes: [{ source, text }],
  doubts: [],
})
const reading = (claim_id: string, ...builds_on: string[]) => ({
  ...rule(claim_id, 0),
  quotes: [],
  builds_on,
})
const paragraph = (
  text: string,
  claim_ids: string[],
  finding_ids: string[] = [],
  sources: number[] = [],
) => ({
  ...block(claim_ids, finding_ids),
  text,
  sources,
})
const risk = (finding_id: string, ...claim_ids: string[]) => ({
  ...finding(finding_id, ...claim_ids),
  title: `title ${finding_id}`,
  explanation: `explanation ${finding_id}`,
})
const articles = [1, 2, 3].map(number => ({ number, article: `${number}` }))

test('long evidence stands in full where the report is about it, and the short answer only names it', () => {
  const answer = paragraph('In short.', ['c1'])
  const law = paragraph('What the law says.', ['c1'])
  const made = report({
    sections: [section('answer', answer), section('applicable_law', law)],
    statements: [rule('c1', 2)],
    findings: [],
    sources: articles,
  })
  const { margins } = layoutOf(made)
  const [short, full] = [margins.get(answer as never), margins.get(law as never)]
  assert.deepEqual(
    full?.full.map(item => item.quotes[0]?.source),
    [2],
  )
  assert.deepEqual([full?.named, full?.folded], [[], []])
  assert.deepEqual(short?.full, [])
  assert.deepEqual(
    short?.named.map(item => [item.source.number, item.quote]),
    [[2, LONG]],
  )
  assert.deepEqual(
    short?.folded.map(item => item.statement.claim_id),
    ['c1'],
  )
})

test('an article that a linked finding rests on opens with the quote of that finding', () => {
  const answer = paragraph('In short.', [], ['f1'], [2])
  const made = report({
    sections: [section('answer', answer), section('risks', paragraph('Risks.', [], ['f1'], [2]))],
    statements: [rule('c1', 2, 'three months')],
    findings: [risk('f1', 'c1')],
    sources: articles,
  })
  const named = layoutOf(made).margins.get(answer as never)?.named
  assert.deepEqual(
    named?.map(item => [item.source.number, item.quote]),
    [[2, 'three months']],
  )
})

test('beside a finding with a long risk there is room for more evidence', () => {
  const law = paragraph('What the law says.', ['c1'])
  const isFull = (consequence: string) => {
    const about = { ...risk('f1', 'c1'), risk: { consequence, confidence_reason: '', lawyer_question: null } }
    const made = report({
      sections: [section('applicable_law', law), section('risks', paragraph('Risks.', [], ['f1']))],
      statements: [rule('c1', 1)],
      findings: [about],
      sources: articles,
    })
    return layoutOf(made).margins.get(about as never)?.full.length === 1
  }
  assert.deepEqual([isFull('Short.'), isFull('A long consequence.'.repeat(10))], [false, true])
})

test('articles that are only named stand in the order of the law', () => {
  const answer = paragraph('In short.', [], [], [1, 2, 3, 4])
  const sources = ['113', '23', '1-1', '23-2'].map((article, at) => ({ number: at + 1, article }))
  const { margins } = layoutOf(
    report({ sections: [section('answer', answer)], statements: [], findings: [], sources }),
  )
  assert.deepEqual(
    margins.get(answer as never)?.named.map(item => item.source.article),
    ['1-1', '23', '23-2', '113'],
  )
})

test('short evidence stands beside every text that rests on it', () => {
  const [answer, law] = [paragraph('In short.', ['c1']), paragraph('What the law says.', ['c1'])]
  const { margins } = layoutOf(
    report({
      sections: [section('answer', answer), section('applicable_law', law)],
      statements: [rule('c1', 1, 'three months')],
      findings: [],
      sources: articles,
    }),
  )
  for (const place of [answer, law]) {
    const margin = margins.get(place as never)
    assert.deepEqual([margin?.full.length, margin?.named, margin?.folded], [1, [], []])
  }
})

test('a paragraph is left out only if the finding under it says the same with the same evidence', () => {
  const [f1, c1, c2] = [risk('f1', 'c1'), rule('c1', 1), rule('c2', 2)]
  const same = 'title f1. explanation f1'
  const isShown = (text: string, claim_ids: string[]) => {
    const about = paragraph(text, claim_ids, ['f1'])
    const made = { statements: [c1, c2], findings: [f1], sources: articles }
    const { margins } = layoutOf(report({ ...made, sections: [section('risks', about)] }))
    return margins.has(about as never)
  }
  assert.deepEqual([isShown(same, ['c1']), isShown('title f1', [])], [false, false])
  assert.equal(isShown(`${same} Ask a lawyer.`, ['c1']), true)
  assert.equal(isShown(same, ['c1', 'c2']), true)
})

test('nothing gets lost, however a report is put together', () => {
  // A fixed series of numbers that looks random, so that every run tries the same reports.
  let state = 7
  const upTo = (limit: number) => {
    state = (state * 48271) % 2147483647
    return state % limit
  }
  const some = (names: string[], most: number) =>
    [...new Set(Array.from({ length: upTo(most + 1) }, () => names[upTo(names.length)] ?? ''))].filter(
      Boolean,
    )
  let folded = 0
  for (let round = 0; round < 300; round++) {
    const rules = Array.from({ length: upTo(6) }, (_, at) =>
      rule(`r${at}`, 1 + upTo(3), `quote ${upTo(4)} ${upTo(2) ? LONG : ''}`),
    )
    const readings = Array.from({ length: upTo(4) }, (_, at) =>
      reading(`i${at}`, ...some([...rules.map(item => item.claim_id), `i${at - 1}`], 4)),
    )
    const claims = [...rules, ...readings].map(item => item.claim_id)
    const findings = Array.from({ length: upTo(4) }, (_, at) => risk(`f${at}`, ...some(claims, 3)))
    const says = [
      'Some text.',
      ...[...rules, ...readings].map(item => item.text),
      ...findings.flatMap(item => [item.explanation, `${item.title}. ${item.explanation}`]),
    ]
    const made = report({
      sections: ['answer', 'applicable_law', 'analysis', 'risks'].map(kind =>
        section(
          kind,
          ...Array.from({ length: upTo(3) }, () =>
            paragraph(
              says[upTo(says.length)] ?? '',
              some(claims, 3),
              some(
                findings.map(item => item.finding_id),
                2,
              ),
              [1 + upTo(3)],
            ),
          ),
        ),
      ),
      statements: [...rules, ...readings],
      findings,
      sources: articles,
    })
    const { margins, under, left } = layoutOf(made)
    const texts = [...margins.keys()].map(place => ('explanation' in place ? place.explanation : place.text))
    const full = [...margins.values()].flatMap(margin => margin.full)
    for (const item of made.statements) {
      const isTold = full.some(({ statement }) => statement === item) || texts.includes(item.text)
      assert.ok(isTold, `round ${round}: ${item.claim_id} stands nowhere in full`)
      for (const quote of item.quotes) {
        const isShown = full.some(({ quotes }) =>
          quotes.some(({ source, text }) => source === quote.source && text === quote.text),
        )
        assert.ok(isShown, `round ${round}: the quote of ${item.claim_id} stands nowhere in full`)
      }
    }
    for (const margin of margins.values()) {
      folded += margin.folded.length
      const named = margin.named.map(item => item.source.number)
      for (const quote of margin.folded.flatMap(item => item.quotes)) {
        const quoted = margin.full.flatMap(item => item.quotes).map(({ source }) => source)
        assert.ok(
          [...named, ...quoted].includes(quote.source),
          `round ${round}: a folded article has no name`,
        )
      }
    }
    const shown = [...[...under.values()].flat(), ...left.findings].map(item => item.finding_id).sort()
    assert.deepEqual(shown, findings.map(item => item.finding_id).sort())
  }
  assert.ok(folded > 100, 'the reports must be long enough to fold something')
})

test('only a numbered clause is called by its number', () => {
  assert.equal(clauseLabel('1.2', WORDS.eng), 'Clause 1.2')
  assert.equal(clauseLabel('fragment 1', WORDS.eng), 'fragment 1')
})
