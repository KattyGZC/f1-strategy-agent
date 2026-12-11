import { useEffect, useReducer, useRef } from 'react'

import type { ApiClient } from '../api/client.ts'
import { failureMessage, UNREACHABLE } from '../api/errors.ts'
import { reduceAnswer, type Answer, type AnswerAction } from './answer.ts'
import { answerEvents, InvalidStreamError } from './events.ts'

/** The answer to the last question asked; asking again or leaving the screen drops the one
 * still streaming, which cancels it on the server too (ADR 0022). */
export function useAnswer(client: ApiClient): [Answer | null, (question: string) => void] {
  const [answer, dispatch] = useReducer(reduceAnswer, null)
  const inFlight = useRef<AbortController | null>(null)
  useEffect(() => () => inFlight.current?.abort(), [])

  const ask = (question: string) => {
    inFlight.current?.abort()
    const controller = new AbortController()
    inFlight.current = controller
    dispatch({ kind: 'asked', question })
    void stream(client, question, controller.signal, (action) => {
      if (!controller.signal.aborted) {
        dispatch(action)
      }
    })
  }

  return [answer, ask]
}

async function stream(
  client: ApiClient,
  question: string,
  signal: AbortSignal,
  dispatch: (action: AnswerAction) => void,
) {
  try {
    const { data, error, response } = await client.POST('/api/answers', {
      body: { question },
      parseAs: 'stream',
      signal,
    })
    if (error?.code === 'assistant_paused') {
      const resumesAt =
        'resumes_at' in error && typeof error.resumes_at === 'string' ? error.resumes_at : null
      dispatch({ kind: 'paused', resumesAt })
      return
    }
    if (!data) {
      dispatch({ kind: 'failed', message: failureMessage(error, response) })
      return
    }
    for await (const event of answerEvents(data, signal)) {
      dispatch({ kind: 'event', event })
    }
    dispatch({ kind: 'ended' })
  } catch (cause) {
    dispatch({
      kind: 'failed',
      message: cause instanceof InvalidStreamError ? cause.message : UNREACHABLE,
    })
  }
}
