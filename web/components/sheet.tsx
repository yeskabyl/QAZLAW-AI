'use client'

import { useEffect, useState } from 'react'
import { clock, duration, fill, seconds } from '@/lib/format'
import type { StatementStatus, StepView, TaskView } from '@/lib/schema'
import { ENDED } from '@/lib/use-task'
import type { Words } from '@/lib/words'
import { nameOf } from './article'
import { useWords } from './language'
import { Mark } from './mark'

type Line = {
  key: string
  who: string
  what: string
  began: string | null
  ended: string | null
  mark: StatementStatus | null
  result: string
  why: string | null
}

const TIME = 'py-3 pr-6 tabular-nums max-md:p-0 max-md:empty:hidden'

/** Who worked on the task, in what order and for how long: like the sheet on which offices sign a paper. */
export function Sheet({ task }: { task: TaskView }) {
  const { language, words } = useWords()
  const isOpen = !ENDED.has(task.status)
  const now = useClock(isOpen)
  const lines = [...task.steps.map(step => lineOf(step, words)), ...decisions(task, words)].sort(byBeginning)
  if (lines.length === 0) return null
  return (
    <section>
      <h2 className="text-xl font-bold">{words.sheet.title}</h2>
      <table className="mt-4 w-full border-collapse text-left">
        <thead className="border-b-2 border-ink max-md:sr-only">
          <tr>
            <th className="py-2 pr-6 font-semibold">{words.sheet.agent}</th>
            <th className="w-28 py-2 pr-6 font-semibold">{words.sheet.began}</th>
            <th className="w-32 py-2 pr-6 font-semibold">{words.sheet.took}</th>
            <th className="w-64 py-2 font-semibold">{words.sheet.result}</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-rule">
          {lines.map(line => {
            const isActive = line.began !== null && line.ended === null
            return (
              <tr
                key={line.key}
                className={`align-top max-md:grid max-md:grid-cols-[5.5rem_4.5rem_1fr] max-md:py-3 ${line.began ? '' : 'text-pencil'}`}
              >
                <td className="py-3 pr-6 max-md:col-span-3 max-md:py-0">
                  <span className="font-semibold">{line.who}</span> {line.what}
                </td>
                <td className={TIME}>{line.began && clock(line.began)}</td>
                <td className={TIME}>
                  {line.began && duration(seconds(line.began, line.ended ?? now), language)}
                </td>
                <td className="py-3 max-md:py-0">
                  <span className="flex items-start gap-2">
                    {line.mark && (
                      <Mark status={line.mark} isNew={line.ended !== null && seconds(line.ended, now) < 5} />
                    )}
                    <span className={isActive ? 'writing font-semibold text-seal' : ''}>
                      {line.result}
                      {line.why && <span className="block text-sm text-crayon">{line.why}</span>}
                    </span>
                  </span>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <Checked task={task} />
    </section>
  )
}

function Checked({ task }: { task: TaskView }) {
  const { words } = useWords()
  const counts = (Object.keys(words.statements) as StatementStatus[]).flatMap(status => {
    const count = task.statements[status] ?? 0
    return count > 0 ? [{ status, count }] : []
  })
  if (counts.length === 0) return null
  return (
    <div className="mt-6">
      <h3 className="font-semibold">{words.sheet.statements}</h3>
      <ul className="mt-2 flex flex-wrap gap-x-7 gap-y-2">
        {counts.map(({ status, count }) => (
          <li key={status} className="flex items-center gap-2">
            <Mark status={status} />
            {words.statements[status][0]}: <span className="font-semibold tabular-nums">{count}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

/** Everything that the search has brought so far, also what the report will not use. */
export function Found({ task }: { task: TaskView }) {
  const { words } = useWords()
  if (task.sources.length === 0) return null
  return (
    <details open={task.report_id === null}>
      <summary className="text-xl font-bold">
        {words.sheet.found}: {task.sources.length}
      </summary>
      <ul className="mt-4 grid gap-2">
        {task.sources.map(source => (
          <li key={source.evidence_id}>
            <a href={source.url} target="_blank" rel="noreferrer" className="link">
              {nameOf(source, task.reply_language)}
            </a>
            {source.title && `. ${source.title}`}
          </li>
        ))}
      </ul>
    </details>
  )
}

function lineOf(step: StepView, words: Words): Line {
  const [who, usual] = words.agents[step.agent]
  const what = step.step_id === 'parse' ? words.sheet.parse : usual
  const correction = step.cycle > 0 ? ` (${fill(words.sheet.correction, { n: step.cycle })})` : ''
  return {
    key: `${step.step_id} ${step.cycle}`,
    who,
    what: `${what}${correction}`,
    began: step.started_at ?? null,
    ended: step.ended_at ?? null,
    why: step.why ?? null,
    ...resultOf(step, words),
  }
}

function resultOf(step: StepView, words: Words): Pick<Line, 'mark' | 'result'> {
  if (!step.started_at) return { mark: null, result: words.sheet.planned }
  if (!step.ended_at) return { mark: null, result: words.sheet.working }
  switch (step.outcome) {
    case 'completed':
      return { mark: 'verified_fact', result: words.sheet.done }
    case 'capped':
      return { mark: 'unconfirmed', result: words.sheet.capped }
    case 'failed':
      return { mark: 'rejected', result: words.sheet.failed }
    default:
      return { mark: 'unconfirmed', result: words.sheet.stopped }
  }
}

/** The owner of the task signs too: whether the text of a contract may leave. */
function decisions(task: TaskView, words: Words): Line[] {
  return task.questions.map(question => {
    const isOpen = question.decided_at === null
    const isEnded = ENDED.has(task.status)
    const answer = question.approved ? words.sheet.allowed : words.sheet.refused
    return {
      key: question.approval_id,
      who: words.sheet.you,
      what: isOpen ? words.sheet.waiting : answer,
      began: question.asked_at,
      ended: question.decided_at ?? (isEnded ? task.ended_at : null),
      mark: isOpen ? (isEnded ? 'unconfirmed' : null) : question.approved ? 'verified_fact' : 'rejected',
      result: isOpen
        ? isEnded
          ? words.sheet.stopped
          : words.task.statuses.awaiting_approval
        : question.approved
          ? words.sheet.consent
          : words.sheet.refusal,
      why: null,
    }
  })
}

function byBeginning(one: Line, other: Line): number {
  if (one.began === null || other.began === null)
    return Number(one.began === null) - Number(other.began === null)
  return new Date(one.began).getTime() - new Date(other.began).getTime()
}

function useClock(isRunning: boolean): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!isRunning) return
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [isRunning])
  return now
}
