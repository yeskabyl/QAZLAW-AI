'use client'

import { useRouter } from 'next/navigation'
import { type FormEvent, useState } from 'react'
import { api, type Refusal, refusalFrom } from '@/lib/api'
import { useWords } from './language'
import { Problem, TermsSentence, useTerms } from './parts'
import { Readiness, useStatus } from './readiness'

export function Ask() {
  const { words } = useWords()
  const router = useRouter()
  const status = useStatus()
  const [terms, change] = useTerms()
  const [isBusy, setIsBusy] = useState(false)
  const [problem, setProblem] = useState<Refusal | null>(null)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const text = String(new FormData(event.currentTarget).get('question')).trim()
    setIsBusy(true)
    setProblem(null)
    try {
      const { task_id } = await api.ask({ text, reply_language: terms.language, as_of: terms.day })
      router.push(`/task/?id=${task_id}`)
    } catch (error) {
      setProblem(refusalFrom(error))
      setIsBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="grid gap-5">
      <h1>
        <label htmlFor="question" className="text-3xl font-bold tracking-tight sm:text-4xl">
          {words.ask.title}
        </label>
      </h1>
      <div className="sheet max-w-[56rem]">
        <textarea
          id="question"
          name="question"
          rows={4}
          required
          minLength={3}
          maxLength={4000}
          placeholder={words.ask.placeholder}
          className="block w-full resize-y rounded-[3px] px-5 pt-5 pb-3 text-xl leading-relaxed sm:px-7 sm:pt-6"
        />
        <div className="flex flex-wrap items-center justify-between gap-x-8 gap-y-3 px-5 pb-5 sm:px-7 sm:pb-6">
          <TermsSentence text={words.ask.sentence} dayLabel={words.ask.day} terms={terms} change={change} />
          <button type="submit" className="button" disabled={isBusy}>
            {words.ask.submit}
          </button>
        </div>
      </div>
      {problem && <Problem error={problem} />}
      <Readiness status={status} />
    </form>
  )
}
