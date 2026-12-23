'use client'

import { useCallback, useState } from 'react'
import { api } from '@/lib/api'
import { clock, duration, fill, seconds } from '@/lib/format'
import type { AgentMessage, Trace, TraceSpan } from '@/lib/schema'
import { useAnswer } from '@/lib/use-answer'
import type { Words } from '@/lib/words'
import { useWords } from './language'
import { Panel } from './panel'
import { Problem } from './parts'

type Open = { title: string; ref: string }

const INSIDE = ['', 'pl-6 sm:pl-8', 'pl-12 sm:pl-16'] // a tool call stands under its agent, a search under its call

/** The complete record, loaded only when somebody opens it. */
export function Record({ id, version }: { id: string; version: number }) {
  const { words } = useWords()
  const [isOpen, setIsOpen] = useState(false)
  return (
    <details onToggle={event => setIsOpen(event.currentTarget.open)} className="no-print">
      <summary className="text-xl font-bold">{words.trace.title}</summary>
      <p className="mt-2 max-w-[68ch] text-pencil">{words.trace.intro}</p>
      {isOpen && <Lines key={version} id={id} />}
    </details>
  )
}

function Lines({ id }: { id: string }) {
  const { language, words } = useWords()
  const ask = useCallback(() => api.trace(id), [id])
  const { answer: trace, problem, load } = useAnswer(ask)
  const [shown, setShown] = useState<Open | null>(null)
  if (problem) return <Problem error={problem} again={load} />
  if (!trace) return <p className="mt-4">{words.loading}</p>
  return (
    <>
      <ul className="mt-5 divide-y divide-rule border-y border-rule">
        {inOrder(trace).map(({ span, depth }) => (
          <li
            key={span.span_id}
            className={`flex flex-wrap items-baseline gap-x-5 gap-y-1 py-2 ${INSIDE[Math.min(depth, 2)]}`}
          >
            <span className="text-pencil tabular-nums">{clock(span.started_at)}</span>
            <span className={depth > 0 ? '' : 'font-semibold'}>
              {words.trace.kinds[span.kind]} {titleOf(span, words)}
              {(span.attempt ?? 1) > 1 && `, ${fill(words.trace.attempt, { n: span.attempt ?? 1 })}`}
            </span>
            {span.ended_at && (
              <span className="tabular-nums">
                {duration(seconds(span.started_at, span.ended_at), language)}
              </span>
            )}
            {span.kind === 'model_call' && span.usage && (
              <span className="text-pencil">
                {fill(words.trace.tokens, {
                  input: span.usage.input_tokens ?? 0,
                  output: span.usage.output_tokens ?? 0,
                })}
              </span>
            )}
            {span.failure && <span className="font-medium text-crayon">{span.failure}</span>}
            <Content span={span} words={words} show={setShown} />
          </li>
        ))}
      </ul>
      {trace.messages.length > 0 && (
        <>
          <h3 className="mt-8 font-semibold">{words.trace.messages}</h3>
          <ul className="mt-2 grid gap-1.5">
            {trace.messages.map(message => (
              <Message key={message.message_id} message={message} words={words} />
            ))}
          </ul>
        </>
      )}
      {shown && <Text id={id} open={shown} close={() => setShown(null)} />}
    </>
  )
}

function titleOf(span: TraceSpan, words: Words): string {
  if (span.kind === 'agent_run' && span.agent) return `«${words.agents[span.agent][0]}»`
  return span.name
}

function Content({ span, words, show }: { span: TraceSpan; words: Words; show: (open: Open) => void }) {
  const parts = [
    [words.trace.got, span.input_ref],
    [words.trace.returned, span.output_ref],
  ] as const
  return parts.map(
    ([name, ref]) =>
      ref && (
        <button
          key={name}
          type="button"
          className="link"
          onClick={() => show({ title: `${name}: ${titleOf(span, words)}`, ref })}
        >
          {name}
        </button>
      ),
  )
}

function Message({ message, words }: { message: AgentMessage; words: Words }) {
  const kind = message.body.kind ?? 'run_result'
  return (
    <li>
      <span className="text-pencil tabular-nums">{clock(message.sent_at)}</span>{' '}
      {words.agents[message.sender][0]} → {words.agents[message.recipient][0]}: {words.trace.bodies[kind]}
    </li>
  )
}

function Text({ id, open, close }: { id: string; open: Open; close: () => void }) {
  const { words } = useWords()
  const ask = useCallback(() => api.content(id, open.ref), [id, open.ref])
  const { answer, problem } = useAnswer(ask)
  return (
    <Panel title={open.title} close={close}>
      <h2 className="text-2xl font-bold">{open.title}</h2>
      {problem && <Problem error={problem} />}
      <pre className="font-sans text-sm break-words whitespace-pre-wrap">
        {answer === null ? !problem && words.loading : readable(answer)}
      </pre>
    </Panel>
  )
}

/** Stored content is JSON, and some of it is text inside. That text is shown with its own line breaks. */
function readable(text: string): string {
  let value: unknown
  try {
    value = JSON.parse(text)
  } catch {
    return text
  }
  if (typeof value === 'string') return readable(value)
  if (Array.isArray(value) && value.every(item => typeof item === 'string'))
    return value.map(readable).join('\n\n')
  return JSON.stringify(value, null, 2).replaceAll('\\n', '\n')
}

/** Every agent run, and under it what it did. */
function inOrder(trace: Trace): { span: TraceSpan; depth: number }[] {
  const known = new Set(trace.spans.map(span => span.span_id))
  const isTop = (span: TraceSpan) => !span.parent_id || !known.has(span.parent_id)
  const sorted = trace.spans.toSorted((one, other) => one.started_at.localeCompare(other.started_at))
  const under = (parent: TraceSpan, depth: number): { span: TraceSpan; depth: number }[] => [
    { span: parent, depth },
    ...sorted.filter(span => span.parent_id === parent.span_id).flatMap(span => under(span, depth + 1)),
  ]
  return sorted.filter(isTop).flatMap(span => under(span, 0))
}
