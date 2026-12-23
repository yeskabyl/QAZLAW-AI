'use client'

import { useRouter } from 'next/navigation'
import { type DragEvent, type FormEvent, useState } from 'react'
import { api, type Refusal, refusalFrom } from '@/lib/api'
import { day, fill, kilobytes } from '@/lib/format'
import type { StoredDocument } from '@/lib/schema'
import { useAnswer } from '@/lib/use-answer'
import { useWords } from './language'
import { Problem, Removal, TermsSentence, useTerms } from './parts'
import { Readiness, useStatus } from './readiness'

export function Contracts() {
  const { language, words } = useWords()
  const status = useStatus()
  const { answer: documents, problem, load, setProblem } = useAnswer(api.documents)
  const [isBusy, setIsBusy] = useState(false)
  const [isOver, setIsOver] = useState(false)
  const [open, setOpen] = useState<string | null>(null)

  async function upload(file: File | undefined) {
    if (!file || isBusy) return
    setIsBusy(true)
    setProblem(null)
    try {
      const stored = await api.upload(file, language)
      await load()
      setOpen(stored.document_id)
    } catch (error) {
      setProblem(refusalFrom(error))
    } finally {
      setIsBusy(false)
    }
  }

  async function remove(id: string) {
    try {
      await api.deleteDocument(id)
      await load()
    } catch (error) {
      setProblem(refusalFrom(error))
    }
  }

  function drop(event: DragEvent) {
    event.preventDefault()
    setIsOver(false)
    void upload(event.dataTransfer.files[0])
  }

  return (
    <>
      <h1 className="text-3xl font-bold tracking-tight sm:text-4xl">{words.contracts.title}</h1>
      <p className="mt-4 max-w-[64ch] text-lg">
        {fill(words.contracts.intro, { days: status?.document_days ?? 30 })}
      </p>
      {/* biome-ignore lint/a11y/noStaticElementInteractions: dropping is an extra way; the button does the same */}
      <div
        onDragOver={event => {
          event.preventDefault()
          setIsOver(true)
        }}
        onDragLeave={() => setIsOver(false)}
        onDrop={drop}
        className={`sheet mt-8 flex max-w-[56rem] flex-wrap items-center gap-x-5 gap-y-3 p-6 outline-2 -outline-offset-8 outline-dashed ${isOver ? 'outline-seal' : 'outline-rule'} sm:p-10`}
      >
        <label
          htmlFor="file"
          className="button has-focus-visible:outline-3 has-focus-visible:outline-offset-2 has-focus-visible:outline-seal"
        >
          {isBusy ? words.contracts.uploading : words.contracts.choose}
          <input
            id="file"
            type="file"
            accept=".pdf,.docx"
            disabled={isBusy}
            className="sr-only"
            onChange={event => {
              void upload(event.target.files?.[0])
              event.target.value = ''
            }}
          />
        </label>
        <span className="text-pencil">{fill(words.contracts.drop, { n: status?.max_upload_mb ?? 10 })}</span>
      </div>
      <div className="mt-5 grid gap-3">
        {problem && <Problem error={problem} />}
        {status && status.worker !== 'with_model' && <Readiness status={status}> </Readiness>}
      </div>
      {documents?.length === 0 && <p className="mt-8 text-pencil">{words.contracts.none}</p>}
      {documents && documents.length > 0 && (
        <ul className="mt-10 divide-y divide-rule border-y border-rule">
          {documents.map(item => (
            <Row
              key={item.document_id}
              item={item}
              isOpen={open === item.document_id}
              toggle={() => setOpen(open === item.document_id ? null : item.document_id)}
              remove={() => remove(item.document_id)}
            />
          ))}
        </ul>
      )}
    </>
  )
}

function Row(props: { item: StoredDocument; isOpen: boolean; toggle: () => void; remove: () => void }) {
  const { language, words } = useWords()
  const { item } = props
  const dates = { from: day(item.created_at, language), to: day(item.delete_after, language) }
  return (
    <li className="grid gap-4 py-5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-8 gap-y-2">
        <div className="min-w-0">
          <p className="font-medium break-words">{item.name || item.kind.toUpperCase()}</p>
          <p className="text-pencil">
            {kilobytes(item.size, language)}, {fill(words.contracts.kept, dates)}
          </p>
        </div>
        <div className="flex flex-wrap items-baseline gap-x-6 gap-y-2">
          <button type="button" className="link" aria-expanded={props.isOpen} onClick={props.toggle}>
            {words.contracts.review}
          </button>
          <Removal question={words.contracts.sure} yes={words.contracts.yes} act={props.remove} />
        </div>
      </div>
      {props.isOpen && <Review id={item.document_id} />}
    </li>
  )
}

function Review({ id }: { id: string }) {
  const { words } = useWords()
  const router = useRouter()
  const [terms, change] = useTerms()
  const [isBusy, setIsBusy] = useState(false)
  const [problem, setProblem] = useState<Refusal | null>(null)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setIsBusy(true)
    try {
      const { task_id } = await api.review(id, { reply_language: terms.language, as_of: terms.day })
      router.push(`/task/?id=${task_id}`)
    } catch (error) {
      setProblem(refusalFrom(error))
      setIsBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="sheet grid max-w-[56rem] gap-3 p-5 sm:p-7">
      <TermsSentence
        text={words.contracts.sentence}
        dayLabel={words.contracts.signed}
        terms={terms}
        change={change}
      />
      <p className="text-pencil">{words.contracts.unsigned}</p>
      {problem && <Problem error={problem} />}
      <button type="submit" className="button mt-2 justify-self-start" disabled={isBusy}>
        {words.contracts.submit}
      </button>
    </form>
  )
}
