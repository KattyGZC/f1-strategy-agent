import { useEffect, useState } from 'react'

import type { ApiClient } from '../api/client.ts'
import { failureMessage, UNREACHABLE } from '../api/errors.ts'
import type { components } from '../api/schema.ts'
import { TourHost } from '../guide/TourHost.tsx'
import { AnswerPanel } from './AnswerPanel.tsx'
import { AskForm } from './AskForm.tsx'
import { DeclinedOffer } from './DeclinedOffer.tsx'
import { ASSISTANT_STATE_NOTICE } from './labels.ts'
import { PausedAssistant } from './PausedAssistant.tsx'
import type { LoadExample } from './recording.ts'
import { useAnswer } from './useAnswer.ts'

type Schemas = components['schemas']
type Status = Schemas['AssistantResponse']
type Suggestion = Schemas['SuggestionResponse']

type StatusState =
  { kind: 'loading' } | { kind: 'loaded'; status: Status } | { kind: 'failed'; message: string }

interface Props {
  client: ApiClient
  loadExample: LoadExample
}

export function AssistantScreen({ client, loadExample }: Readonly<Props>) {
  const [status, setStatus] = useState<StatusState>({ kind: 'loading' })

  useEffect(() => {
    const controller = new AbortController()
    client
      .GET('/api/assistant', { signal: controller.signal })
      .then(({ data, error, response }) =>
        setStatus(
          data
            ? { kind: 'loaded', status: data }
            : { kind: 'failed', message: failureMessage(error, response) },
        ),
      )
      .catch(() => {
        if (!controller.signal.aborted) {
          setStatus({ kind: 'failed', message: UNREACHABLE })
        }
      })
    return () => controller.abort()
  }, [client])

  switch (status.kind) {
    case 'loading':
      return <p className="notice">Loading the assistant...</p>
    case 'failed':
      return (
        <p className="notice" role="alert">
          Could not reach the assistant: {status.message}
        </p>
      )
    case 'loaded': {
      const { state, question_max_chars: maxChars, suggestions, resumes_at } = status.status
      if (state === 'paused') {
        return <PausedAssistant resumesAt={resumes_at} loadExample={loadExample} />
      }
      return state === 'available' && maxChars !== null ? (
        <Assistant
          client={client}
          maxChars={maxChars}
          suggestions={suggestions}
          loadExample={loadExample}
        />
      ) : (
        <p className="notice">{ASSISTANT_STATE_NOTICE[state]}</p>
      )
    }
  }
}

interface AssistantProps {
  client: ApiClient
  maxChars: number
  suggestions: readonly Suggestion[]
  loadExample: LoadExample
}

function Assistant({ client, maxChars, suggestions, loadExample }: Readonly<AssistantProps>) {
  const [answer, ask] = useAnswer(client)
  const [opened, setOpened] = useState<number | null>(null)

  if (answer?.ending.kind === 'paused') {
    return <PausedAssistant resumesAt={answer.ending.resumesAt} loadExample={loadExample} />
  }

  const askNow = (question: string) => {
    setOpened(null)
    ask(question)
  }

  return (
    <div className="assistant">
      <section className="assistant-intro">
        <h2 className="hero">Ask about a past race</h2>
        <p className="muted">
          The assistant looks the facts up in the race data before it answers. Every number links to
          the row it came from.
        </p>
        <TourHost tour="assistant" />
      </section>
      <AskForm
        maxChars={maxChars}
        suggestions={suggestions}
        busy={answer?.ending.kind === 'streaming'}
        onAsk={askNow}
      />
      {answer === null ? null : (
        <AnswerPanel answer={answer} opened={opened} onOpen={setOpened}>
          <DeclinedOffer declined={answer.declined} suggestions={suggestions} onAsk={askNow} />
        </AnswerPanel>
      )}
    </div>
  )
}
