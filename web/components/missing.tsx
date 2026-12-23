'use client'

import Link from 'next/link'
import { useWords } from './language'

export function Missing() {
  const { words } = useWords()
  return (
    <>
      <h1 className="text-3xl font-bold">{words.missing.title}</h1>
      <Link href="/" className="link mt-4 inline-block">
        {words.missing.back}
      </Link>
    </>
  )
}
