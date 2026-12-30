'use client'

import Link from 'next/link'
import { api } from '@/lib/api'
import { day, fill } from '@/lib/format'
import type { OwnedTask } from '@/lib/schema'
import { useAnswer } from '@/lib/use-answer'
import { Introduction } from './introduction'
import { useWords } from './language'
import { Problem } from './parts'

const GROUPS = ['explained', 'found'] as const

/** The first page of the demo: what the platform is, and recorded tasks instead of a form. */
export function Examples() {
  const { words } = useWords()
  const { answer: examples, problem, load } = useAnswer(api.examples)
  return (
    <div className="grid items-start gap-12 lg:grid-cols-2 lg:gap-16">
      <Introduction />
      <div className="grid gap-12">
        {problem && <Problem error={problem} again={load} />}
        {examples &&
          GROUPS.map(group => (
            <section key={group}>
              <h2 className="text-xl font-bold">{words.demo[group].title}</h2>
              <p className="mt-2 text-pencil">{words.demo[group].how}</p>
              <ul className="mt-4 divide-y divide-rule border-y border-rule">
                {examples[group].map(task => (
                  <Example key={task.task_id} task={task} />
                ))}
              </ul>
            </section>
          ))}
      </div>
    </div>
  )
}

function Example({ task: { task_id, request } }: { task: OwnedTask }) {
  const { language, words } = useWords()
  const { answer: documents } = useAnswer(api.documents)
  const contract = documents?.find(item => item.document_id === request.document_ids?.[0])
  return (
    <li className="py-4">
      <Link href={`/task/?id=${task_id}`} className="link font-medium">
        {request.text}
      </Link>
      <p className="mt-1 text-pencil">
        {contract && <span className="block">{fill(words.task.contract, { name: contract.name })}</span>}
        {fill(words.task.asOf, { day: day(request.as_of, language) })}
      </p>
    </li>
  )
}
