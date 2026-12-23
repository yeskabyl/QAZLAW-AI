'use client'

import { createContext, type ReactNode, useContext, useEffect, useMemo, useSyncExternalStore } from 'react'
import type { Language } from '@/lib/schema'
import { WORDS, type Words } from '@/lib/words'

const KEY = 'qazlaw-language'
const listeners = new Set<() => void>()

function chosen(): Language {
  const kept = localStorage.getItem(KEY)
  if (kept === 'rus' || kept === 'kaz' || kept === 'eng') return kept
  const [first] = navigator.language.split('-')
  return first === 'kk' ? 'kaz' : first === 'en' ? 'eng' : 'rus'
}

function choose(language: Language) {
  localStorage.setItem(KEY, language)
  for (const listener of listeners) listener()
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

type Value = { language: Language; words: Words; choose: (language: Language) => void }

const Context = createContext<Value>({ language: 'rus', words: WORDS.rus, choose })

export function LanguageProvider({ children }: { children: ReactNode }) {
  const language = useSyncExternalStore(subscribe, chosen, () => 'rus' as const)
  const value = useMemo(() => ({ language, words: WORDS[language], choose }), [language])
  useEffect(() => {
    document.documentElement.lang = value.words.tag
  }, [value])
  return <Context value={value}>{children}</Context>
}

export function useWords() {
  return useContext(Context)
}
