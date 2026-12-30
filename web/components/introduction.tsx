'use client'

import type { StatementStatus } from '@/lib/schema'
import { useWords } from './language'
import { Mark } from './mark'

const EXPLAINED: StatementStatus[] = ['verified_fact', 'interpretation', 'unconfirmed']

/** What the platform does and what its three most important marks mean, for somebody who sees it first. */
export function Introduction() {
  const { words } = useWords()
  return (
    <section>
      <h1 className="max-w-[17ch] text-4xl leading-[1.1] font-bold tracking-tight sm:text-[3.25rem]">
        {words.signIn.title}
      </h1>
      <p className="mt-6 max-w-[58ch] text-lg">{words.signIn.intro}</p>
      <dl className="mt-8 grid max-w-[58ch] gap-5">
        {EXPLAINED.map(status => (
          <div key={status} className="grid grid-cols-[1.5rem_1fr] gap-x-4">
            <Mark status={status} />
            <dt className="font-semibold">{words.statements[status][0]}</dt>
            <dd className="col-start-2 text-pencil">{words.statements[status][1]}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}
