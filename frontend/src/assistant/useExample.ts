import { useEffect, useReducer, useState } from 'react'

import { reduceAnswer, type Answer } from './answer.ts'
import { ExampleError, type LoadExample } from './recording.ts'

export type Example =
  { kind: 'loading' } | { kind: 'failed'; message: string } | { kind: 'playing'; answer: Answer }

export const EXAMPLE_UNREACHABLE = 'the example is unreachable'

/** The recorded example, replayed with the timing it was recorded with (spec, criterion 9). */
export function useExample(load: LoadExample): Example {
  const [answer, dispatch] = useReducer(reduceAnswer, null)
  const [failure, setFailure] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    const timers: ReturnType<typeof setTimeout>[] = []
    load(controller.signal).then(
      ({ question, events }) => {
        if (controller.signal.aborted) {
          return
        }
        dispatch({ kind: 'asked', question })
        for (const { at_ms: atMs, event } of events) {
          timers.push(setTimeout(() => dispatch({ kind: 'event', event }), atMs))
        }
      },
      (cause: unknown) => {
        if (!controller.signal.aborted) {
          setFailure(cause instanceof ExampleError ? cause.message : EXAMPLE_UNREACHABLE)
        }
      },
    )
    return () => {
      controller.abort()
      timers.forEach(clearTimeout)
    }
  }, [load])

  if (failure !== null) {
    return { kind: 'failed', message: failure }
  }
  return answer === null ? { kind: 'loading' } : { kind: 'playing', answer }
}
