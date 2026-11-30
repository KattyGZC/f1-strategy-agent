import { useEffect, useState } from 'react'

import type { ApiClient } from '../api/client.ts'
import { failureMessage, UNREACHABLE } from '../api/errors.ts'
import type { components } from '../api/schema.ts'
import { AnswerView } from './AnswerView.tsx'
import { AskForm } from './AskForm.tsx'
import { ASSISTANT_STATE_NOTICE } from './labels.ts'
import { SourcePanel } from './SourcePanel.tsx'
import { useAnswer } from './useAnswer.ts'

type Schemas = components['schemas']
type Status = Schemas['AssistantResponse']
type Suggestion = Schemas['SuggestionResponse']

type StatusState =
  { kind: 'loading' } | { kind: 'loaded'; status: Status } | { kind: 'failed'; message: string }

interface Props {
  client: ApiClient
}

export function AssistantScreen({ client }: Readonly<Props>) {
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
      const { state, question_max_chars: maxChars, suggestions } = status.status
      return state === 'available' && maxChars !== null ? (
        <Assistant client={client} maxChars={maxChars} suggestions={suggestions} />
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
}

function Assistant({ client, maxChars, suggestions }: Readonly<AssistantProps>) {
  const [answer, ask] = useAnswer(client)
  const [opened, setOpened] = useState<number | null>(null)
  const source = opened === null ? undefined : answer?.sources.get(opened)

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
      </section>
      <AskForm
        maxChars={maxChars}
        suggestions={suggestions}
        busy={answer?.ending.kind === 'streaming'}
        onAsk={askNow}
      />
      {answer === null ? null : (
        <div className="assistant-answer">
          <AnswerView answer={answer} opened={opened} onCite={setOpened} />
          {opened === null || source === undefined ? null : (
            <SourcePanel number={opened} source={source} onClose={() => setOpened(null)} />
          )}
        </div>
      )}
    </div>
  )
}
