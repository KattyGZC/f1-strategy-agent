import type { ReactNode } from 'react'

import type { Answer, Step } from './answer.ts'
import { DECLINE_LABEL, STEP_STATUS_LABEL, TOOL_STEP_LABEL } from './labels.ts'
import { Prose } from './Prose.tsx'

interface Props {
  answer: Answer
  opened: number | null
  onCite(number: number): void
  /** What the answer offers next, shown below it. */
  children?: ReactNode
}

export function AnswerView({ answer, opened, onCite, children }: Readonly<Props>) {
  const { question, steps, pieces, sources, declined, ending } = answer
  const streaming = ending.kind === 'streaming'

  return (
    <section className="answer panel" aria-label="Answer" aria-busy={streaming}>
      <p className="label">Question</p>
      <p className="answer-question">{question}</p>
      <Steps steps={steps} />
      {streaming && steps.length === 0 && pieces.length === 0 ? (
        <p className="muted">Thinking...</p>
      ) : null}
      <Prose pieces={pieces} sources={sources} opened={opened} onCite={onCite} />
      {declined === null ? null : <p className="declined">{DECLINE_LABEL[declined.reason]}</p>}
      {children}
      {ending.kind === 'failed' ? (
        <p className="answer-failed" role="alert">
          The answer stopped: {ending.message}
        </p>
      ) : null}
    </section>
  )
}

function Steps({ steps }: Readonly<{ steps: readonly Step[] }>) {
  return steps.length === 0 ? null : (
    <ol className="steps" aria-label="Steps">
      {steps.map(({ step, tool, status }) => (
        <li key={step} className={`step step--${status}`}>
          <span>{TOOL_STEP_LABEL[tool]}</span>
          <span className="label">{STEP_STATUS_LABEL[status]}</span>
        </li>
      ))}
    </ol>
  )
}
