'use client'

import { useEffect, useRef } from 'react'
import { day, fill } from '@/lib/format'
import { around } from '@/lib/quote'
import type { Language, SourceView } from '@/lib/schema'
import { WORDS } from '@/lib/words'
import { Panel } from './panel'

const TAGS: Record<Language, string> = { rus: 'ru', kaz: 'kk', eng: 'en' }

export function nameOf(source: { act: string; article: string }, language: Language): string {
  return `${source.act}, ${fill(WORDS[language].report.article, { n: source.article })}`
}

/** The whole article with the quote marked in it, so that a reader can check it in its context. */
export function Article(props: {
  source: SourceView
  quote: string | undefined
  language: Language
  close: () => void
}) {
  const { source, quote, language } = props
  const words = WORDS[language].report
  const marked = useRef<HTMLElement>(null)
  const parts = quote ? around(source.text, quote) : null
  useEffect(() => {
    marked.current?.scrollIntoView({ block: 'center' })
  }, [])
  return (
    <Panel title={nameOf(source, language)} close={props.close}>
      <header>
        <p className="text-pencil">{source.act}</p>
        <h2 className="mt-1 text-2xl font-bold first-letter:uppercase" lang={TAGS[source.language]}>
          {fill(words.article, { n: source.article })}
          {source.title && `. ${source.title}`}
        </h2>
        <Standing source={source} language={language} />
        <a href={source.url} target="_blank" rel="noreferrer" className="link mt-3 inline-block">
          {words.atSource}
        </a>
      </header>
      <p className="verbatim text-lg" lang={TAGS[source.language]}>
        {parts ? (
          <>
            {parts[0]}
            <mark ref={marked}>{parts[1]}</mark>
            {parts[2]}
          </>
        ) : (
          source.text
        )}
      </p>
    </Panel>
  )
}

/** Whether this text applied on the day in question. The note names the edition itself if it did. */
export function Standing({ source, language }: { source: SourceView; language: Language }) {
  const words = WORDS[language].report
  const isDoubtful = source.currency !== 'in_force'
  return (
    <div className="mt-2 text-sm">
      {isDoubtful && (
        <p className="text-pencil">{fill(words.edition, { day: day(source.edition_date, language) })}</p>
      )}
      <p className={isDoubtful ? 'font-medium text-crayon' : 'text-pencil'}>{source.currency_note}</p>
      {source.changed && <p className="font-medium text-crayon">{words.changed}</p>}
    </div>
  )
}
