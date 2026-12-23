'use client'

import { type ReactNode, useEffect, useRef } from 'react'
import { useWords } from './language'

/** Something to read beside the page. Escape, the button and a click outside close it. */
export function Panel(props: { title: string; close: () => void; children: ReactNode }) {
  const { words } = useWords()
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    const outside = (event: MouseEvent) => event.target === element && element?.close()
    element?.addEventListener('click', outside)
    return () => element?.removeEventListener('click', outside)
  }, [])
  return (
    <dialog ref={dialog} onClose={props.close} aria-label={props.title}>
      <div className="grid gap-5 p-6 sm:p-10">
        <button type="button" className="link justify-self-end" onClick={() => dialog.current?.close()}>
          {words.close}
        </button>
        {props.children}
      </div>
    </dialog>
  )
}
