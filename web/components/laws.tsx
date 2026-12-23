'use client'

import { useCallback } from 'react'
import { api } from '@/lib/api'
import { day, fill, moment } from '@/lib/format'
import { useAnswer } from '@/lib/use-answer'
import { useWords } from './language'
import { Problem } from './parts'
import { useStatus } from './readiness'

export function Laws() {
  const { language, words } = useWords()
  const status = useStatus()
  // The law exists in Russian and Kazakh only.
  const ask = useCallback(() => api.laws(language === 'kaz' ? 'kaz' : 'rus'), [language])
  const { answer: laws, problem, load } = useAnswer(ask)
  const checked = status?.laws_checked_at
  return (
    <>
      <h1 className="text-3xl font-bold tracking-tight sm:text-4xl">{words.laws.title}</h1>
      <p className="mt-4 max-w-[60ch] text-lg">{words.laws.intro}</p>
      {problem && <Problem error={problem} again={load} />}
      {laws?.length === 0 && <p className="mt-6">{words.laws.never}</p>}
      {laws && laws.length > 0 && (
        <>
          {checked && (
            <p className="mt-2 text-pencil">
              {fill(words.laws.checked, { moment: moment(checked, language) })}
            </p>
          )}
          <table className="mt-8 w-full border-collapse text-left">
            <thead className="border-b-2 border-ink max-md:sr-only">
              <tr>
                <th className="py-2 pr-6 font-semibold">{words.laws.act}</th>
                <th className="py-2 pr-6 font-semibold">{words.laws.adopted}</th>
                <th className="py-2 font-semibold">{words.laws.edition}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-rule">
              {laws.map(law => (
                <tr key={law.act_id} className="align-baseline max-md:grid max-md:py-3">
                  <td className="py-3 pr-6 max-md:py-0.5">
                    <a href={law.source_url} target="_blank" rel="noreferrer" className="link font-medium">
                      {law.title}
                    </a>
                    {law.status !== 'in_force' && (
                      <span className="ml-2 text-crayon">{words.laws.statuses[law.status]}</span>
                    )}
                  </td>
                  <td className="py-3 pr-6 text-pencil max-md:py-0.5 md:whitespace-nowrap">
                    {[
                      law.adoption_date && day(law.adoption_date, language),
                      law.act_number && fill(words.laws.number, { n: law.act_number }),
                    ]
                      .filter(Boolean)
                      .join(', ')}
                  </td>
                  <td className="py-3 max-md:py-0.5 md:whitespace-nowrap">
                    {day(law.edition_date, language)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </>
  )
}
