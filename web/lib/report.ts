import { fill } from './format.ts'
import type { BlockView, FindingView, QuoteView, ReportView, StatementView } from './schema'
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

/** What stands in the margin: each statement once, whether the text on the left says it, and new quotes. */
export function basisOf(statements: readonly StatementView[], text: string) {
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

/** "1.2" becomes "Clause 1.2". A clause without a number has a name in words, which stays as it is. */
export function clauseLabel(name: string, words: Words): string {
  return /^\d/.test(name) ? fill(words.report.clause, { name }) : name
}
