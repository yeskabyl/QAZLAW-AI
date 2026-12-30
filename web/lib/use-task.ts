import { useEffect, useState } from 'react'
import { api, type Refusal, refusalFrom } from './api'
import { addressOf, IS_DEMO } from './demo'
import type { TaskStatus, TaskView } from './schema'

export const ENDED: ReadonlySet<TaskStatus> = new Set(['completed', 'partial', 'failed', 'cancelled'])

const AGAIN_MS = 3000
const FINAL = new Set(['not_found', 'not_signed_in', 'invalid_request'])

/**
 * The task as it is now, and again whenever it changes.
 *
 * Every event carries the whole task. So a lost connection only has to be opened again: the browser does that
 * by itself, except when the server answered with an error, which is handled here.
 */
export function useTask(id: string) {
  const [task, setTask] = useState<TaskView | null>(null)
  const [problem, setProblem] = useState<Refusal | null>(null)
  const [isLost, setIsLost] = useState(false)

  useEffect(() => {
    let source: EventSource | undefined
    let timer: ReturnType<typeof setTimeout> | undefined
    let isGone = false
    const begin = IS_DEMO ? lookOnce : connect // recorded tasks do not change

    function connect() {
      source = new EventSource(addressOf(`tasks/${id}/events`))
      source.addEventListener('open', () => setIsLost(false))
      source.addEventListener('task', event => {
        setTask(JSON.parse(event.data) as TaskView)
        setProblem(null)
      })
      source.addEventListener('end', () => source?.close())
      source.addEventListener('error', () => {
        setIsLost(true)
        if (source?.readyState === EventSource.CLOSED) void lookOnce()
      })
    }

    async function lookOnce() {
      try {
        const found = await api.task(id)
        if (isGone) return
        setTask(found)
        if (ENDED.has(found.status)) {
          setIsLost(false)
          return
        }
      } catch (error) {
        if (isGone) return
        const refusal = refusalFrom(error)
        setProblem(refusal)
        if (FINAL.has(refusal.code)) {
          setIsLost(false)
          return
        }
      }
      timer = setTimeout(begin, AGAIN_MS)
    }

    begin()
    return () => {
      isGone = true
      clearTimeout(timer)
      source?.close()
    }
  }, [id])

  return { task, problem, isLost }
}
