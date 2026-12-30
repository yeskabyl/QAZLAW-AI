'use client'

import { useRouter, useSearchParams } from 'next/navigation'
import { useCallback, useEffect, useState } from 'react'
import { api, type Refusal, refusalFrom } from '@/lib/api'
import { addressOf, IS_DEMO } from '@/lib/demo'
import { day, fill } from '@/lib/format'
import type { ReportView, TaskView } from '@/lib/schema'
import { ENDED, useTask } from '@/lib/use-task'
import { Approval } from './approval'
import { useWords } from './language'
import { Problem, Removal } from './parts'
import { Report } from './report'
import { Found, Sheet } from './sheet'
import { Record } from './trace'

export function Task() {
  const { words } = useWords()
  const id = useSearchParams().get('id')
  return id ? <OneTask key={id} id={id} /> : <p>{words.task.notChosen}</p>
}

function OneTask({ id }: { id: string }) {
  const { words } = useWords()
  const { task, problem, isLost } = useTask(id)
  const { report, problem: missing } = useReport(task?.report_id ?? null)
  if (!task) return problem ? <Problem error={problem} /> : <p className="text-pencil">{words.loading}</p>
  return (
    <div className="grid gap-12">
      <Head task={task} />
      {isLost && <p role="status">{words.task.lost}</p>}
      {problem && <Problem error={problem} />}
      {missing && <Problem error={missing} />}
      {task.approval && <Approval request={task.approval} />}
      {report && <Report report={report} />}
      <Sheet task={task} />
      <Found task={task} />
      <Record id={id} version={task.version} />
    </div>
  )
}

function useReport(id: string | null) {
  const [report, setReport] = useState<ReportView | null>(null)
  const [problem, setProblem] = useState<Refusal | null>(null)
  useEffect(() => {
    if (id) api.report(id).then(setReport, error => setProblem(refusalFrom(error)))
  }, [id])
  return { report, problem }
}

function Head({ task }: { task: TaskView }) {
  const { language, words } = useWords()
  const router = useRouter()
  const [problem, setProblem] = useState<Refusal | null>(null)
  const [isStopping, setIsStopping] = useState(false)
  const isOpen = !ENDED.has(task.status)

  const failed = (error: unknown) => {
    setProblem(refusalFrom(error))
    setIsStopping(false)
  }
  const stop = () => {
    setIsStopping(true)
    api.stop(task.task_id).catch(failed)
  }
  const remove = () => api.deleteTask(task.task_id).then(() => router.push('/'), failed)

  return (
    <header>
      <h1 className="max-w-[36ch] text-2xl leading-snug font-bold tracking-tight break-words whitespace-pre-line sm:text-[2rem]">
        {task.question}
      </h1>
      <p className="mt-3 text-pencil">
        {task.document_id && <ContractName id={task.document_id} />}
        {fill(words.task.asOf, { day: day(task.as_of, language) })}
      </p>
      <div className="mt-6 flex flex-wrap items-baseline gap-x-7 gap-y-2">
        <p role="status" className="text-lg font-bold">
          {words.task.statuses[task.status]}
        </p>
        <div className="no-print flex flex-wrap items-baseline gap-x-7 gap-y-2">
          {isOpen && (
            <button type="button" className="link" disabled={isStopping} onClick={stop}>
              {words.stop}
            </button>
          )}
          {task.report_id && (
            <>
              <a href={addressOf(`reports/${task.report_id}/markdown`)} download="report.md" className="link">
                {words.task.download}
              </a>
              <button type="button" className="link" onClick={() => window.print()}>
                {words.task.print}
              </button>
            </>
          )}
          {!isOpen && !IS_DEMO && (
            <Removal question={words.earlier.sure} yes={words.earlier.yes} act={remove} />
          )}
        </div>
      </div>
      {task.status === 'failed' && (
        <p className="mt-4 max-w-[64ch]">{fill(words.task.broken, { id: task.task_id })}</p>
      )}
      {task.status === 'partial' && <p className="mt-4 max-w-[64ch]">{words.task.partly}</p>}
      {problem && <Problem error={problem} />}
    </header>
  )
}

function ContractName({ id }: { id: string }) {
  const { words } = useWords()
  const [name, setName] = useState<string | null>(null)
  const look = useCallback(() => {
    api.document(id).then(
      found => setName(fill(words.task.contract, { name: found.name })),
      error => setName(refusalFrom(error).code === 'not_found' ? words.task.contractGone : null),
    )
  }, [id, words])
  useEffect(look, [look])
  return name && <span className="block">{name}</span>
}
