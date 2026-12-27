'use client'

import { type ReactNode, useState } from 'react'
import { fill } from '@/lib/format'
import { type Basis, clauseLabel, type Layout, layoutOf, type Margin, type Place } from '@/lib/report'
import type {
  BlockView,
  ClauseView,
  FindingView,
  QuoteView,
  ReportView,
  RiskLevel,
  SourceView,
  StatementStatus,
} from '@/lib/schema'
import { WORDS } from '@/lib/words'
import { Article, nameOf, Standing } from './article'
import { Mark, toneOf } from './mark'

type Show = (source: number, quote?: string) => void
type Viewing = { report: ReportView; show: Show }
type Context = Viewing & { layout: Layout }

/** A report, in its own language: every statement on the left, what it rests on in the margin. */
export function Report({ report }: { report: ReportView }) {
  const [shown, setShown] = useState<{ source: SourceView; quote: string | undefined } | null>(null)
  const words = WORDS[report.language].report
  const show: Show = (number, quote) => {
    const source = report.sources.find(item => item.number === number)
    if (source) setShown({ source, quote })
  }
  const isListOfArticles = report.sections.some(section => section.kind === 'sources')
  const layout = layoutOf(report)
  const { left } = layout
  const context = { report, layout, show }

  return (
    <div className="sheet px-5 py-8 sm:px-10 sm:py-12" lang={WORDS[report.language].tag}>
      {report.ai_generated && <p className="mb-8 text-pencil">{words.byAi}</p>}
      <div className="grid gap-12">
        {report.sections.map(section => (
          <Section key={section.kind} title={section.title}>
            {section.blocks.map((block, place) => (
              <Block
                // biome-ignore lint/suspicious/noArrayIndexKey: a finished report never changes
                key={place}
                block={block}
                isLaw={section.kind === 'sources'}
                {...context}
              />
            ))}
          </Section>
        ))}
        {left.findings.length + left.statements.length > 0 && (
          <Section title={words.leftOut}>
            {left.findings.map(finding => (
              <Finding key={finding.finding_id} finding={finding} {...context} />
            ))}
            {left.statements.map(item => (
              <Glossed key={item.claim_id} place={item} status={item.status} label={item.label} {...context}>
                <p className="text-lg">{item.text}</p>
              </Glossed>
            ))}
          </Section>
        )}
        {report.clauses.length > 0 && (
          <Section title={words.clauses}>
            {report.clauses.map((clause, place) => (
              <Clause
                key={clause.clause_id}
                clause={clause}
                isNewPart={clause.heading !== report.clauses[place - 1]?.heading}
                {...context}
              />
            ))}
          </Section>
        )}
        {report.sources.length > 0 && !isListOfArticles && (
          <Section title={words.sources}>
            <ol className="grid gap-6">
              {report.sources.map(source => (
                <li key={source.number} className="max-w-[48rem]">
                  <p className="font-medium">
                    {nameOf(source, report.language)}
                    {source.title && `. ${source.title}`}
                  </p>
                  <Standing source={source} language={report.language} />
                  <button type="button" className="no-print link mt-1" onClick={() => show(source.number)}>
                    {words.openArticle}
                  </button>
                </li>
              ))}
            </ol>
          </Section>
        )}
        <Section title={words.limits}>
          <ul className="grid max-w-[48rem] list-disc gap-2 pl-5">
            {report.limitations.map(limit => (
              <li key={limit}>{limit}</li>
            ))}
          </ul>
        </Section>
      </div>
      {shown && <Article {...shown} language={report.language} close={() => setShown(null)} />}
    </div>
  )
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h2 className="mb-5 text-2xl font-bold tracking-tight">{title}</h2>
      <div className="grid gap-8">{children}</div>
    </section>
  )
}

/**
 * Something said, with its mark on the left and what it rests on in the margin. The seal belongs to words
 * that were checked. A paragraph that only retells them has none; the seal then stands in the margin.
 */
function Glossed(
  props: Context & {
    place: Place
    status: StatementStatus | null
    label: string | null
    isRetold?: boolean
    isLaw?: boolean
    id?: string
    children: ReactNode
  },
) {
  const { status, report, show } = props
  const margin = props.layout.margins.get(props.place)
  const tone = status && toneOf(status)
  const isSealed = tone === 'text-seal' && !props.isRetold
  return (
    <div id={props.id} className="glossed">
      <div className={status ? 'grid grid-cols-[1.5rem_minmax(0,1fr)] gap-x-4' : ''}>
        {status && (isSealed || tone !== 'text-seal' ? <Mark status={status} /> : <span />)}
        <div>
          {props.children}
          {status && (
            <p className={`mt-1 text-sm font-semibold ${isSealed ? tone : 'text-pencil'}`}>{props.label}</p>
          )}
          <Doubts doubts={margin?.doubts ?? []} report={report} />
        </div>
      </div>
      {margin && <Gloss margin={margin} isLaw={props.isLaw ?? false} report={report} show={show} />}
    </div>
  )
}

function Block(props: Context & { block: BlockView; isLaw: boolean }) {
  const { block, isLaw, ...context } = props
  const { report, layout } = context
  const here = layout.under.get(block) ?? []
  const elsewhere = report.findings.filter(
    item => block.finding_ids.includes(item.finding_id) && !here.includes(item),
  )
  return (
    <>
      {layout.margins.has(block) && (
        <Glossed
          place={block}
          status={block.status}
          label={block.label}
          isRetold={block.retold}
          isLaw={isLaw}
          {...context}
        >
          <p className={isLaw ? 'verbatim text-lg' : 'text-lg whitespace-pre-line'}>{block.text}</p>
          {elsewhere.map(item => (
            <p key={item.finding_id}>
              <a href={`#finding-${item.finding_id}`} className="link">
                {item.title}
              </a>
            </p>
          ))}
        </Glossed>
      )}
      {here.map(item => (
        <Finding key={item.finding_id} finding={item} {...context} />
      ))}
    </>
  )
}

function Doubts({ doubts, report }: { doubts: string[]; report: ReportView }) {
  const words = WORDS[report.language].report
  if (doubts.length === 0) return null
  return (
    <div className="mt-2 text-sm">
      <p className="font-medium">{words.why}:</p>
      <ul className="list-disc pl-5 text-pencil">
        {doubts.map(doubt => (
          <li key={doubt}>{doubt}</li>
        ))}
      </ul>
    </div>
  )
}

function Gloss(props: Viewing & { margin: Margin; isLaw: boolean }) {
  const { margin, isLaw, report, show } = props
  const { full, named, folded } = margin
  if (full.length + named.length + folded.length === 0) return null
  // A warning about an article must not disappear in a list of numbers.
  const isPlain = ({ source }: Margin['named'][number]) =>
    !isLaw && source.currency === 'in_force' && !source.changed
  const plain = named.filter(isPlain)
  const acts = [...new Set(plain.map(item => item.source.act))]
  return (
    <aside className="grid content-start gap-5 max-[62rem]:pl-10">
      {full.map(item => (
        <Evidence key={item.statement.claim_id} basis={item} report={report} show={show} />
      ))}
      {acts.map(act => (
        <div key={act} className="text-sm">
          <p>{act}</p>
          <ul className="flex flex-wrap gap-x-4">
            {plain
              .filter(item => item.source.act === act)
              .map(({ source, quote }) => (
                <li key={source.number}>
                  <button type="button" className="link py-1" onClick={() => show(source.number, quote)}>
                    {fill(WORDS[report.language].report.article, { n: source.article })}
                  </button>
                </li>
              ))}
          </ul>
        </div>
      ))}
      {named
        .filter(item => !isPlain(item))
        .map(({ source, quote }) => (
          <div key={source.number}>
            <button
              type="button"
              className="link text-left text-sm"
              onClick={() => show(source.number, quote)}
            >
              {nameOf(source, report.language)}
            </button>
            {source.title && <p className="text-sm">{source.title}</p>}
            <Standing source={source} language={report.language} />
          </div>
        ))}
      {folded.length > 0 && (
        <details className="folded">
          <summary className="text-sm font-medium text-seal">
            {fill(WORDS[report.language].report.basis, { n: folded.length })}
          </summary>
          <div className="mt-4 grid gap-5">
            {folded.map(item => (
              <Evidence key={item.statement.claim_id} basis={item} report={report} show={show} />
            ))}
          </div>
        </details>
      )}
    </aside>
  )
}

/** A statement, unless the text beside it says it already, and the exact words of the law for it. */
function Evidence({ basis, report, show }: Viewing & { basis: Basis }) {
  const { statement, isSaid, quotes } = basis
  return (
    <div className="grid gap-3">
      {!isSaid && (
        <div className="grid grid-cols-[1.5rem_minmax(0,1fr)] gap-x-3">
          <Mark status={statement.status} />
          <div>
            <p>{statement.text}</p>
            <p className={`text-sm font-semibold ${toneOf(statement.status)}`}>{statement.label}</p>
          </div>
        </div>
      )}
      {quotes.map(quote => (
        <Quote key={`${quote.source} ${quote.text}`} quote={quote} report={report} show={show} />
      ))}
    </div>
  )
}

function Quote({ quote, report, show }: Viewing & { quote: QuoteView }) {
  const source = report.sources.find(item => item.number === quote.source)
  if (!source) return null
  return (
    <div>
      <button type="button" className="link text-left text-sm" onClick={() => show(quote.source, quote.text)}>
        {nameOf(source, report.language)}
      </button>
      <p className="verbatim mt-1" lang={WORDS[source.language].tag}>
        <mark>{quote.text}</mark>
      </p>
      {(source.currency !== 'in_force' || source.changed) && (
        <Standing source={source} language={report.language} />
      )}
    </div>
  )
}

const HEIGHT: Record<RiskLevel, number> = { informational: 0, low: 1, medium: 2, high: 3, critical: 4 }

function Risk({ finding }: { finding: FindingView }) {
  const { risk } = finding
  return (
    <p className="flex flex-wrap items-center gap-x-3 text-sm">
      {risk && (
        <>
          <span className="flex gap-0.5" aria-hidden="true">
            {[1, 2, 3, 4].map(step => (
              <span
                key={step}
                className={`h-3 w-1.5 ${step <= HEIGHT[risk.level] ? 'bg-crayon' : 'bg-rule'}`}
              />
            ))}
          </span>
          <span className="font-semibold">{risk.label}</span>
        </>
      )}
      <span>{finding.kind_label}</span>
    </p>
  )
}

function Finding({ finding, ...context }: Context & { finding: FindingView }) {
  const { report } = context
  const all = WORDS[report.language]
  const { risk } = finding
  return (
    <Glossed
      id={`finding-${finding.finding_id}`}
      place={finding}
      status={finding.status}
      label={finding.label}
      {...context}
    >
      <div className="grid gap-2">
        <h3 className="text-lg font-semibold">{finding.title}</h3>
        <Risk finding={finding} />
        <p className="whitespace-pre-line">{finding.explanation}</p>
        {risk && (
          <>
            <p className="whitespace-pre-line">{risk.consequence}</p>
            <p className="text-sm text-pencil first-letter:uppercase">
              {risk.confidence_label}. {risk.confidence_reason}
            </p>
            {risk.lawyer_question && (
              <p>
                <span className="font-semibold">{all.report.forLawyer}:</span> {risk.lawyer_question}
              </p>
            )}
          </>
        )}
        {finding.clause_ids.length > 0 && (
          <p className="flex flex-wrap gap-x-4 text-sm">
            {finding.clause_ids.map((id, place) => (
              <a key={id} href={`#clause-${id}`} className="link first-letter:uppercase">
                {clauseLabel(finding.clauses[place] ?? id, all)}
              </a>
            ))}
          </p>
        )}
      </div>
    </Glossed>
  )
}

function Clause(props: Context & { clause: ClauseView; isNewPart: boolean }) {
  const { clause, report, show } = props
  const words = WORDS[report.language].report
  const findings = report.findings.filter(item => clause.finding_ids.includes(item.finding_id))
  const sources = report.sources.filter(item => clause.sources.includes(item.number))
  const Name = clause.heading ? 'h4' : 'h3'
  const isMissed = !clause.reviewed && report.ai_generated
  const hasNotes =
    clause.summary || isMissed || findings.length + clause.obligations.length + sources.length > 0
  return (
    <div id={`clause-${clause.clause_id}`}>
      {props.isNewPart && clause.heading && (
        <h3 className="verbatim mb-3 text-lg font-bold">{clause.heading}</h3>
      )}
      <div className="glossed">
        <div>
          <Name className="font-semibold first-letter:uppercase">
            {clause.name}
            {clause.page && (
              <span className="font-normal text-pencil"> ({fill(words.page, { n: clause.page })})</span>
            )}
          </Name>
          <p className="verbatim mt-1">{clause.text}</p>
        </div>
        {hasNotes && (
          <aside className="grid content-start gap-3 border-l-2 border-rule pl-5 text-sm">
            {clause.summary && <p className="text-base">{clause.summary}</p>}
            {isMissed && (
              <p className="font-medium text-crayon first-letter:uppercase">{words.notReviewed}</p>
            )}
            {findings.map(finding => (
              <div key={finding.finding_id}>
                <a href={`#finding-${finding.finding_id}`} className="link text-base font-medium">
                  {finding.title}
                </a>
                <Risk finding={finding} />
              </div>
            ))}
            {clause.obligations.length > 0 && (
              <div>
                <p className="font-semibold">{words.duties}</p>
                <ul className="grid gap-1">
                  {clause.obligations.map(item => (
                    <li key={`${item.party} ${item.duty}`}>
                      {item.party}: {item.duty}
                      {item.deadline && ` (${fill(words.deadline, { deadline: item.deadline })})`}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {sources.length > 0 && (
              <div>
                <p className="font-semibold">{words.close}</p>
                <ul className="grid gap-1.5">
                  {sources.map(source => (
                    <li key={source.number}>
                      <button type="button" className="link text-left" onClick={() => show(source.number)}>
                        {nameOf(source, report.language)}
                      </button>
                      {source.title && <span className="block">{source.title}</span>}
                      {source.changed && <span className="block text-crayon">{words.changed}</span>}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </aside>
        )}
      </div>
    </div>
  )
}
