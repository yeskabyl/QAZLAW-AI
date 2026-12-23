'use client'

import { Fragment, type ReactNode, useState } from 'react'
import type { Refusal } from '@/lib/api'
import { fill, today } from '@/lib/format'
import type { Language } from '@/lib/schema'
import { useWords } from './language'

/** What went wrong, in words, and a way out if there is one. */
export function Problem({ error, again }: { error: Refusal; again?: () => void }) {
  const { words } = useWords()
  const text =
    error.code === 'file_refused'
      ? error.message // the server says why, in the chosen language
      : fill(words.errors[error.code], { wait: error.waitSeconds })
  return (
    <div role="alert" className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
      <p className="font-medium text-crayon">{text}</p>
      {again && (
        <button type="button" className="link" onClick={again}>
          {words.again}
        </button>
      )}
    </div>
  )
}

/** A deletion that asks once more, in the same place. */
export function Removal({ question, yes, act }: { question: string; yes: string; act: () => void }) {
  const { words } = useWords()
  const [isAsking, setIsAsking] = useState(false)
  if (!isAsking)
    return (
      <button type="button" className="link" onClick={() => setIsAsking(true)}>
        {words.remove}
      </button>
    )
  return (
    <span className="inline-flex flex-wrap items-baseline gap-x-4 gap-y-1">
      <span>{question}</span>
      <button type="button" className="link font-semibold" onClick={act}>
        {yes}
      </button>
      <button type="button" className="link" onClick={() => setIsAsking(false)}>
        {words.keep}
      </button>
    </span>
  )
}

/** Puts elements into the places of a sentence: `Answer in {language} under the law of {day}`. */
export function Sentence({ text, parts }: { text: string; parts: Record<string, ReactNode> }) {
  return text
    .split(/(\{\w+\})/)
    .map(piece => (
      <Fragment key={piece}>{piece.startsWith('{') ? parts[piece.slice(1, -1)] : piece}</Fragment>
    ))
}

type Terms = { language: Language; day: string }

/** In which language to answer, and under the law of which day. */
export function useTerms(): [Terms, (change: Partial<Terms>) => void] {
  const { language } = useWords()
  const [chosen, setChosen] = useState<Partial<Terms>>({})
  return [{ language, day: today(), ...chosen }, change => setChosen(before => ({ ...before, ...change }))]
}

export function TermsSentence(props: {
  text: string
  dayLabel: string
  terms: Terms
  change: (change: Partial<Terms>) => void
}) {
  const { words } = useWords()
  return (
    <p className="leading-10">
      <Sentence
        text={props.text}
        parts={{
          language: (
            <select
              className="choice"
              aria-label={words.ask.language}
              value={props.terms.language}
              onChange={event => props.change({ language: event.target.value as Language })}
            >
              {Object.entries(words.ask.languages).map(([key, name]) => (
                <option key={key} value={key}>
                  {name}
                </option>
              ))}
            </select>
          ),
          day: (
            <input
              type="date"
              required
              className="choice"
              aria-label={props.dayLabel}
              min="1995-01-01"
              max={today()}
              value={props.terms.day}
              onChange={event => props.change({ day: event.target.value })}
            />
          ),
        }}
      />
    </p>
  )
}
