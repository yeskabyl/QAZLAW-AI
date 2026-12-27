import { fill } from './format.ts'
import type { BlockView, FindingView, QuoteView, ReportView, SourceView, StatementView } from './schema'
import type { Words } from './words'

/** The statements with these IDs, and those that they build on. */
export function statementsBehind(ids: readonly string[], report: ReportView): StatementView[] {
  const found = new Map<string, StatementView>()
  const open = [...ids]
  for (let id = open.shift(); id !== undefined; id = open.shift()) {
    const statement = report.statements.find(item => item.claim_id === id)
    if (statement && !found.has(id)) {
      found.set(id, statement)
      open.push(...statement.builds_on)
    }
  }
  return [...found.values()]
}

/** Whether a reader has to know more about an article than its name: the edition may not fit, or it was changed since. */
export function hasWarning(source: SourceView): boolean {
  return source.currency !== 'in_force' || source.changed
}

export type Basis = { statement: StatementView; isSaid: boolean; quotes: QuoteView[] }

/** What a text rests on: each statement once, whether the text says it itself, and new quotes. */
export function basisOf(statements: readonly StatementView[], text: string): Basis[] {
  const shown = new Set<string>()
  const isNew = ({ source, text }: QuoteView) => {
    const key = `${source} ${text}`
    return !shown.has(key) && Boolean(shown.add(key))
  }
  return statements
    .map(statement => ({
      statement,
      isSaid: text.includes(statement.text),
      quotes: statement.quotes.filter(isNew),
    }))
    .filter(item => !item.isSaid || item.quotes.length > 0)
}

/** The block under which each finding is shown in full: one about risks, or else the first that names it. */
export function homesOf(report: ReportView): Map<string, BlockView> {
  const homes = new Map<string, BlockView>()
  const about = report.sections.filter(section => section.kind === 'risks')
  const others = report.sections.filter(section => section.kind !== 'risks')
  for (const block of [...about, ...others].flatMap(section => section.blocks)) {
    for (const id of block.finding_ids) if (!homes.has(id)) homes.set(id, block)
  }
  return homes
}

/** What the text does not mention. Its author may leave something out, but a reader must still see it. */
export function leftOut(report: ReportView): { findings: FindingView[]; statements: StatementView[] } {
  const blocks = report.sections.flatMap(section => section.blocks)
  const named = new Set(blocks.flatMap(block => block.finding_ids))
  const cited = [...blocks, ...report.findings].flatMap(item => item.claim_ids)
  const told = new Set(statementsBehind(cited, report))
  return {
    findings: report.findings.filter(item => !named.has(item.finding_id)),
    statements: report.statements.filter(item => !told.has(item)),
  }
}

/** Something of the report that has a margin beside it. */
export type Place = BlockView | FindingView | StatementView

/** What stands beside a text: evidence in full, articles that are only named, and what a click unfolds. */
export type Margin = {
  full: Basis[]
  named: { source: SourceView; quote: string | undefined }[]
  folded: Basis[]
  doubts: string[]
}

export type Layout = {
  /** The findings that are shown in full under a block. */
  under: Map<BlockView, FindingView[]>
  /** A block is missing here if a finding under it says the same and rests on the same evidence. */
  margins: Map<Place, Margin>
  left: ReturnType<typeof leftOut>
}

/** About eight lines of the margin, in characters: a statement and its quote. */
export const SHORT = 400

/**
 * Where everything stands. A rule can carry a dozen conclusions, and its quotes beside each of them would
 * bury the text. So a statement stands in full where the report is about it. Elsewhere it does so only while
 * the margin stays short. The answer at the top comes last, because it sums up what follows.
 */
export function layoutOf(report: ReportView): Layout {
  const left = leftOut(report)
  const findingHomes = homesOf(report)
  const isSummary = (section: { kind: string }) => section.kind === 'answer'
  const blocks = [
    ...report.sections.filter(section => !isSummary(section)),
    ...report.sections.filter(isSummary),
  ].flatMap(section => section.blocks)
  const under = new Map(
    blocks.map(block => [block, report.findings.filter(item => findingHomes.get(item.finding_id) === block)]),
  )
  const isSaidBelow = (block: BlockView) =>
    under.get(block)?.some(item => {
      const theirs = statementsBehind(item.claim_ids, report)
      return (
        `${item.title}. ${item.explanation}`.includes(block.text) &&
        statementsBehind(block.claim_ids, report).every(statement => theirs.includes(statement))
      )
    })
  const places: Place[] = [
    ...blocks.flatMap(block => [...(under.get(block) ?? []), ...(isSaidBelow(block) ? [] : [block])]),
    ...left.findings,
    ...left.statements,
  ]

  const homes = new Map<StatementView, Place>()
  const settle = (statement: StatementView, place: Place) => {
    if (!homes.has(statement)) homes.set(statement, place)
  }
  for (const place of places) {
    for (const item of report.statements) if (idsOf(place).includes(item.claim_id)) settle(item, place)
  }
  for (const place of places) for (const item of statementsBehind(idsOf(place), report)) settle(item, place)

  const marginOf = (place: Place): Margin => {
    const below: Place[] = under.get(place as BlockView) ?? []
    const behind = statementsBehind(idsOf(place), report).filter(
      item => !below.includes(homes.get(item) as Place),
    )
    const isAtHome = (item: StatementView) => homes.get(item) === place
    // What is at home here comes first, so that it keeps a quote that another statement shares.
    const basis = basisOf(
      [...behind.filter(isAtHome), ...behind.filter(item => !isAtHome(item))],
      textOf(place),
    )
    const guests = basis.filter(item => !isAtHome(item.statement))
    const folded = lengthOf(guests) > roomBeside(place) ? guests : []
    const full = basis.filter(item => !folded.includes(item))
    const passed = new Set(quotesOf(full).map(quote => quote.source))
    for (const quote of below.flatMap(item => quotesOf(statementsBehind(idsOf(item), report)))) {
      passed.add(quote.source)
    }
    const quotes = quotesOf(folded)
    // A paragraph that only links to a finding names its articles too. The quote of the finding is marked then.
    const linked = report.findings.filter(
      item => 'finding_ids' in place && place.finding_ids.includes(item.finding_id),
    )
    const quotable = [...quotes, ...linked.flatMap(item => quotesOf(statementsBehind(idsOf(item), report)))]
    const wanted = new Set([
      ...quotes.map(quote => quote.source),
      ...('sources' in place ? place.sources.filter(number => !passed.has(number)) : []),
    ])
    for (const quote of quotesOf(full)) wanted.delete(quote.source)
    return {
      full,
      named: report.sources
        .filter(source => wanted.has(source.number))
        .sort((one, other) => one.article.localeCompare(other.article, 'en', { numeric: true }))
        .map(source => ({ source, quote: quotable.find(quote => quote.source === source.number)?.text })),
      folded,
      doubts: [...new Set(behind.flatMap(item => [...item.doubts, item.checker_note ?? '']))].filter(Boolean),
    }
  }
  return { under, margins: new Map(places.map(place => [place, marginOf(place)])), left }
}

const idsOf = (place: Place) => ('claim_ids' in place ? place.claim_ids : [place.claim_id])
const textOf = (place: Place) => ('explanation' in place ? place.explanation : place.text)
/** A finding also tells its risk, so there is more room beside it than beside a paragraph. */
const roomBeside = (place: Place) => {
  const risk = 'risk' in place ? place.risk : null
  const told = [risk?.consequence, risk?.confidence_reason, risk?.lawyer_question]
  return SHORT + told.reduce((sum, text) => sum + (text?.length ?? 0), 0)
}
const quotesOf = (items: readonly { quotes: QuoteView[] }[]) => items.flatMap(item => item.quotes)
const lengthOf = (items: readonly Basis[]) =>
  [
    ...items.map(item => (item.isSaid ? '' : item.statement.text)),
    ...quotesOf(items).map(quote => quote.text),
  ]
    .map(text => text.length)
    .reduce((sum, length) => sum + length, 0)

/** "1.2" becomes "Clause 1.2". A clause without a number has a name in words, which stays as it is. */
export function clauseLabel(name: string, words: Words): string {
  return /^\d/.test(name) ? fill(words.report.clause, { name }) : name
}
