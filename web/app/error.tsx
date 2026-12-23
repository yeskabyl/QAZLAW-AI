'use client'

import { useWords } from '@/components/language'

/** Shown instead of a page that has failed. The work itself runs on the server and is not affected. */
export default function Broken() {
  const { words } = useWords()
  return (
    <div role="alert">
      <h1 className="text-3xl font-bold tracking-tight">{words.broken.title}</h1>
      <p className="mt-4 max-w-[60ch] text-lg">{words.broken.text}</p>
      <button type="button" className="button mt-6" onClick={() => window.location.reload()}>
        {words.broken.again}
      </button>
    </div>
  )
}
