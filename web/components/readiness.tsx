'use client'

import { api } from '@/lib/api'
import { fill } from '@/lib/format'
import type { PlatformStatus } from '@/lib/schema'
import { useAnswer } from '@/lib/use-answer'
import { useWords } from './language'

export function useStatus(): PlatformStatus | null {
  return useAnswer(api.status).answer
}

/** Says before somebody asks what will happen: who gets the text, or what is not running. */
export function Readiness({ status, children }: { status: PlatformStatus | null; children?: string }) {
  const { words } = useWords()
  if (!status) return null
  const isAway = status.worker === 'absent'
  const hasNoModel = status.worker === 'without_model'
  return (
    <div className="grid max-w-[68ch] gap-2 text-pencil">
      {isAway && <p className="font-medium text-crayon">{words.ask.noWorker}</p>}
      {hasNoModel ? (
        <p>{words.ask.noModel}</p>
      ) : (
        <p>{children ?? fill(words.ask.leaves, { provider: status.model_provider })}</p>
      )}
    </div>
  )
}
