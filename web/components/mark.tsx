import type { ReactNode } from 'react'
import type { StatementStatus } from '@/lib/schema'

/** How sure we are, as a sign: a seal for what was checked, a pencilled ring for what was not. */
const SIGNS: Record<StatementStatus, { tone: string; sign: ReactNode }> = {
  verified_fact: {
    tone: 'text-seal',
    sign: (
      <>
        <circle cx="12" cy="12" r="10.75" fill="none" stroke="currentColor" strokeWidth="1.5" />
        <circle cx="12" cy="12" r="8.25" fill="currentColor" />
        <path d="m8.2 12.3 2.6 2.6 5-5.4" fill="none" stroke="#fff" strokeWidth="2" />
      </>
    ),
  },
  interpretation: {
    tone: 'text-seal',
    sign: (
      <>
        <circle cx="12" cy="12" r="10.5" fill="none" stroke="currentColor" strokeWidth="2" />
        <path
          d="M7.5 13.5c1.5-3 3-3 4.5-1.5s3 1.5 4.5-1.5"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
        />
      </>
    ),
  },
  assumption: {
    tone: 'text-pencil',
    sign: <Pencilled inside="M9 9.5a3 3 0 1 1 4.2 2.7c-.8.4-1.2.9-1.2 1.8m0 2.5v.5" />,
  },
  missing_information: { tone: 'text-pencil', sign: <Pencilled inside="M7.5 12h.5m3.7 0h.5m3.7 0h.5" /> },
  unconfirmed: { tone: 'text-pencil', sign: <Pencilled inside="M12 7v6m0 3.2v.5" /> },
  rejected: { tone: 'text-crayon', sign: <Pencilled inside="m8.5 8.5 7 7m0-7-7 7" /> },
}

function Pencilled({ inside }: { inside: string }) {
  return (
    <>
      <circle
        cx="12"
        cy="12"
        r="10.5"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeDasharray="3.2 2.3"
      />
      <path d={inside} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
    </>
  )
}

/** Decoration: a label with the same meaning always stands beside it. */
export function Mark({ status, isNew = false }: { status: StatementStatus; isNew?: boolean }) {
  const { tone, sign } = SIGNS[status]
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" className={`size-6 shrink-0 ${tone} ${isNew ? 'stamp' : ''}`}>
      {sign}
    </svg>
  )
}

export function toneOf(status: StatementStatus): string {
  return SIGNS[status].tone
}
