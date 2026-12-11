import { useState } from 'react'

import { formatDate } from '../format.ts'
import { AnswerPanel } from './AnswerPanel.tsx'
import { ASSISTANT_STATE_NOTICE } from './labels.ts'
import type { LoadExample } from './recording.ts'
import { useExample } from './useExample.ts'

interface Props {
  resumesAt: string | null
  loadExample: LoadExample
}

/** The budget is spent: a short notice, and a recorded answer in place of a live one. */
export function PausedAssistant({ resumesAt, loadExample }: Readonly<Props>) {
  const example = useExample(loadExample)
  const [opened, setOpened] = useState<number | null>(null)

  return (
    <div className="assistant">
      <section className="assistant-intro">
        <p className="notice">
          {ASSISTANT_STATE_NOTICE.paused}
          {resumesAt === null
            ? null
            : ` It takes questions again on ${formatDate(resumesAt)} (UTC).`}
        </p>
        <p className="muted">
          Meanwhile, here is an example answer, recorded earlier and replayed as it arrived.
        </p>
      </section>
      {example.kind === 'failed' ? (
        <p className="small muted">The example could not be loaded: {example.message}</p>
      ) : null}
      {example.kind === 'playing' ? (
        <AnswerPanel answer={example.answer} opened={opened} onOpen={setOpened} />
      ) : null}
    </div>
  )
}
