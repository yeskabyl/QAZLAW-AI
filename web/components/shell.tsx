'use client'

import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { type ReactNode, useCallback, useEffect, useState } from 'react'
import { api, type Refusal, refusalFrom, whenSignedOut } from '@/lib/api'
import type { AccountView, Language } from '@/lib/schema'
import { WORDS } from '@/lib/words'
import { useWords } from './language'
import { Problem } from './parts'
import { SignIn } from './sign-in'

const SOURCE_CODE = 'https://github.com/yeskabyl/QAZLAW-AI' // the licence wants users to find it

type Session = AccountView | 'nobody' | 'asking' | Refusal

/** The frame of every page. Its content appears only for somebody who has signed in. */
export function Shell({ children }: { children: ReactNode }) {
  const { words } = useWords()
  const [session, setSession] = useState<Session>('asking')

  const ask = useCallback(() => {
    api.me().then(setSession, error => {
      const refusal = refusalFrom(error)
      setSession(refusal.code === 'not_signed_in' ? 'nobody' : refusal)
    })
  }, [])

  useEffect(() => {
    whenSignedOut(() => setSession('nobody'))
    ask()
  }, [ask])

  const signOut = () => api.signOut().finally(() => setSession('nobody'))
  const isSignedIn = typeof session === 'object' && 'email' in session

  return (
    <div className="mx-auto flex min-h-dvh max-w-[78rem] flex-col px-5 sm:px-8">
      <Header email={isSignedIn ? session.email : null} signOut={signOut} />
      <main className="grow pt-8 pb-20 sm:pt-12">
        {isSignedIn ? (
          children
        ) : session === 'nobody' ? (
          <SignIn signedIn={setSession} />
        ) : session === 'asking' ? (
          <p className="text-pencil">{words.loading}</p>
        ) : (
          <Problem error={session as Refusal} again={ask} />
        )}
      </main>
      <footer className="flex flex-wrap gap-x-6 gap-y-1 border-t border-rule py-5 text-sm text-pencil">
        <p>{words.footer.notAdvice}</p>
        <a href={SOURCE_CODE} target="_blank" rel="noreferrer" className="link no-print">
          {words.footer.sourceCode}
        </a>
      </footer>
    </div>
  )
}

function Header({ email, signOut }: { email: string | null; signOut: () => void }) {
  const { words } = useWords()
  const path = usePathname()
  const pages = [
    ['/', words.nav.questions],
    ['/contracts/', words.nav.contracts],
    ['/laws/', words.nav.laws],
  ] as const
  return (
    <header className="no-print flex flex-wrap items-baseline gap-x-4 gap-y-2 pt-5 sm:gap-x-8">
      <Link href="/" className="text-xl font-extrabold tracking-tight">
        QAZLAW AI
      </Link>
      {email && (
        <nav className="flex gap-6 max-sm:order-last max-sm:w-full">
          {pages.map(([href, name]) => {
            const isHere = path === href || (href === '/' && path.startsWith('/task'))
            return (
              <Link
                key={href}
                href={href}
                aria-current={isHere ? 'page' : undefined}
                className="border-b-3 border-transparent py-2 hover:border-rule aria-[current]:border-seal aria-[current]:font-semibold"
              >
                {name}
              </Link>
            )
          })}
        </nav>
      )}
      <div className="ml-auto flex items-baseline gap-4 sm:gap-6">
        <Languages />
        {email && (
          <button type="button" className="link" onClick={signOut} title={email}>
            {words.signOut}
          </button>
        )}
      </div>
    </header>
  )
}

function Languages() {
  const { language, words, choose } = useWords()
  return (
    <fieldset className="flex" aria-label={words.languageOfPage}>
      {(Object.keys(WORDS) as Language[]).map(key => (
        <button
          key={key}
          type="button"
          lang={WORDS[key].tag}
          aria-pressed={key === language}
          onClick={() => choose(key)}
          className="px-2 py-2 text-pencil hover:text-ink aria-pressed:font-semibold aria-pressed:text-ink"
        >
          {WORDS[key].languageName}
        </button>
      ))}
    </fieldset>
  )
}
