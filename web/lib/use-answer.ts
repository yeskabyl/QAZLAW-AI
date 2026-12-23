import { useCallback, useEffect, useState } from 'react'
import { type Refusal, refusalFrom } from './api'

/** An answer of the server that a page needs. `ask` has to stay the same function between two renders. */
export function useAnswer<T>(ask: () => Promise<T>) {
  const [answer, setAnswer] = useState<T | null>(null)
  const [problem, setProblem] = useState<Refusal | null>(null)
  const load = useCallback(async () => {
    try {
      setAnswer(await ask())
      setProblem(null)
    } catch (error) {
      setProblem(refusalFrom(error))
    }
  }, [ask])
  useEffect(() => {
    void load()
  }, [load])
  return { answer, problem, load, setProblem }
}
