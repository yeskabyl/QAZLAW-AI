'use client'

import { useCallback, useState } from 'react'
import { api, refusalFrom } from '@/lib/api'
import { fill, moment } from '@/lib/format'
import type { OpenApproval } from '@/lib/schema'
import { useAnswer } from '@/lib/use-answer'
import { useWords } from './language'
import { Problem } from './parts'

const PLACEHOLDER = /(\[[A-Z]+_\d+\])/

/** Nothing leaves before the owner has seen the exact text and agreed. */
export function Approval({ request }: { request: OpenApproval }) {
  const { language, words } = useWords()
  const ask = useCallback(() => api.approval(request.approval_id), [request.approval_id])
  const { answer, problem, setProblem } = useAnswer(ask)
  const [isBusy, setIsBusy] = useState(false)
  const isExpired = new Date(request.expires_at).getTime() < Date.now()

  async function decide(approved: boolean) {
    setIsBusy(true)
    try {
      await api.decide(request.approval_id, approved)
    } catch (error) {
      setProblem(refusalFrom(error))
      setIsBusy(false)
    }
  }

  if (isExpired) return <p className="text-lg font-medium text-crayon">{words.approval.expired}</p>
  return (
    <section className="sheet grid gap-5 p-6 sm:p-10">
      <p className="max-w-[68ch] text-lg">{request.summary}</p>
      {request.recipient && (
        <p className="font-semibold">{fill(words.approval.recipient, { name: request.recipient })}</p>
      )}
      {answer && (
        <div>
          <h2 className="font-semibold" id="exact-text">
            {words.approval.exact}
          </h2>
          <section
            aria-labelledby="exact-text"
            // biome-ignore lint/a11y/noNoninteractiveTabindex: the keyboard has to be able to scroll it
            tabIndex={0}
            className="verbatim mt-2 max-h-[28rem] overflow-y-auto border-y-2 border-ink py-4 pr-4"
          >
            {answer.text.split(PLACEHOLDER).map((piece, place) =>
              PLACEHOLDER.test(piece) ? (
                // biome-ignore lint/suspicious/noArrayIndexKey: the text never changes
                <mark key={place}>{piece}</mark>
              ) : (
                piece
              ),
            )}
          </section>
        </div>
      )}
      {problem && <Problem error={problem} />}
      <div className="flex flex-wrap gap-4">
        <button type="button" className="button" disabled={!answer || isBusy} onClick={() => decide(true)}>
          {words.approval.send}
        </button>
        <button
          type="button"
          className="button button-quiet"
          disabled={!answer || isBusy}
          onClick={() => decide(false)}
        >
          {words.approval.keep}
        </button>
      </div>
      <p className="max-w-[68ch] text-pencil">
        {words.approval.otherwise}{' '}
        {fill(words.approval.until, { moment: moment(request.expires_at, language) })}
      </p>
    </section>
  )
}
