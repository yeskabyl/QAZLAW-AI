'use client'

import { type FormEvent, useState } from 'react'
import { api, type Refusal, refusalFrom } from '@/lib/api'
import type { AccountView, StatementStatus } from '@/lib/schema'
import { useWords } from './language'
import { Mark } from './mark'
import { Problem } from './parts'

const EXPLAINED: StatementStatus[] = ['verified_fact', 'interpretation', 'unconfirmed']

export function SignIn({ signedIn }: { signedIn: (account: AccountView) => void }) {
  const { words } = useWords()
  const [isBusy, setIsBusy] = useState(false)
  const [problem, setProblem] = useState<Refusal | null>(null)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    setIsBusy(true)
    setProblem(null)
    try {
      signedIn(await api.signIn(String(data.get('email')), String(data.get('password'))))
    } catch (error) {
      setProblem(refusalFrom(error))
      setIsBusy(false)
    }
  }

  return (
    <div className="grid items-start gap-12 lg:grid-cols-[minmax(0,1fr)_24rem] lg:gap-20">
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
      <form onSubmit={submit} className="sheet grid gap-5 p-6 sm:p-8">
        <div className="grid gap-1.5">
          <label htmlFor="email" className="font-medium">
            {words.signIn.email}
          </label>
          <input id="email" name="email" type="email" autoComplete="username" required className="field" />
        </div>
        <div className="grid gap-1.5">
          <label htmlFor="password" className="font-medium">
            {words.signIn.password}
          </label>
          <input
            id="password"
            name="password"
            type="password"
            autoComplete="current-password"
            required
            className="field"
          />
        </div>
        {problem && <Problem error={problem} />}
        <button type="submit" className="button justify-self-start" disabled={isBusy}>
          {words.signIn.submit}
        </button>
        <p className="text-sm text-pencil">{words.signIn.noAccount}</p>
      </form>
    </div>
  )
}
