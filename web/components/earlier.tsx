'use client'

import Link from 'next/link'
import { api, refusalFrom } from '@/lib/api'
import { fill, moment } from '@/lib/format'
import type { OwnedTask } from '@/lib/schema'
import { useAnswer } from '@/lib/use-answer'
import { useWords } from './language'
import { Problem, Removal } from './parts'

const ENDED = new Set(['completed', 'partial', 'failed', 'cancelled'])

export function Earlier() {
  const { words } = useWords()
  const { answer: tasks, problem, load, setProblem } = useAnswer(api.tasks)
  const { answer: documents } = useAnswer(api.documents)

  const titleOf = ({ request }: OwnedTask) => {
    const id = request.document_ids?.[0]
    if (!id) return request.text.length > 160 ? `${request.text.slice(0, 160)}…` : request.text
    const contract = documents?.find(item => item.document_id === id)
    if (contract) return fill(words.task.contract, { name: contract.name || contract.kind.toUpperCase() })
    return documents ? words.task.contractGone : words.loading
  }

  async function remove(id: string) {
    try {
      await api.deleteTask(id)
      await load()
    } catch (error) {
      setProblem(refusalFrom(error))
    }
  }

  return (
    <section className="mt-16">
      <h2 className="text-xl font-bold">{words.earlier.title}</h2>
      {problem && (
        <div className="mt-4">
          <Problem error={problem} again={load} />
        </div>
      )}
      {tasks?.length === 0 && <p className="mt-3 text-pencil">{words.earlier.none}</p>}
      {tasks && tasks.length > 0 && (
        <ul className="mt-4 divide-y divide-rule border-y border-rule">
          {tasks.map(task => (
            <Row key={task.task_id} task={task} title={titleOf(task)} remove={() => remove(task.task_id)} />
          ))}
        </ul>
      )}
    </section>
  )
}

function Row({ task, title, remove }: { task: OwnedTask; title: string; remove: () => void }) {
  const { language, words } = useWords()
  return (
    <li className="grid gap-x-8 gap-y-1 py-4 md:grid-cols-[minmax(0,1fr)_13rem_12rem]">
      <p className="min-w-0 break-words">
        <Link href={`/task/?id=${task.task_id}`} className="link font-medium">
          {title}
        </Link>
      </p>
      <p>{words.task.statuses[task.status]}</p>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <time dateTime={task.created_at} className="text-pencil">
          {moment(task.created_at, language)}
        </time>
        {ENDED.has(task.status) && (
          <Removal question={words.earlier.sure} yes={words.earlier.yes} act={remove} />
        )}
      </div>
    </li>
  )
}
