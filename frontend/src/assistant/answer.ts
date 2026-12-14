import { withRequestId } from '../api/errors.ts'
import type { components } from '../api/schema.ts'
import type { AnswerEvent } from './events.ts'

type Schemas = components['schemas']
export type Source = Schemas['SourceBody']

/** The answer's prose as it arrived: text, and the citations at the points they cite. */
export type Piece = { kind: 'text'; text: string } | { kind: 'citation'; number: number }

export interface Step {
  step: number
  tool: Schemas['ToolName']
  status: Schemas['StepStatus']
}

export interface Declined {
  reason: Schemas['DeclineReason']
  suggestionId: Schemas['SuggestionId']
}

export type Ending =
  | { kind: 'streaming' }
  | { kind: 'done'; outcome: Schemas['AnswerOutcome'] }
  | { kind: 'failed'; message: string }
  /** The budget is spent; `resumesAt` is null when the provider's own limit paused it (ADR 0022). */
  | { kind: 'paused'; resumesAt: string | null }

export interface Answer {
  question: string
  steps: readonly Step[]
  pieces: readonly Piece[]
  /** Each citation's source, by its number; the API sends it the first time the number appears. */
  sources: ReadonlyMap<number, Source>
  declined: Declined | null
  ending: Ending
}

export type AnswerAction =
  | { kind: 'asked'; question: string }
  | { kind: 'event'; event: AnswerEvent }
  | { kind: 'ended' }
  | { kind: 'failed'; message: string }
  | { kind: 'paused'; resumesAt: string | null }

export const CUT_OFF = 'the connection closed before the answer ended; ask again'

/** The answer to the last question asked; what arrives after the answer ended is ignored. */
export function reduceAnswer(answer: Answer | null, action: AnswerAction): Answer | null {
  if (action.kind === 'asked') {
    return asked(action.question)
  }
  if (answer?.ending.kind !== 'streaming') {
    return answer
  }
  switch (action.kind) {
    case 'event':
      return withEvent(answer, action.event)
    case 'ended':
      return { ...answer, ending: { kind: 'failed', message: CUT_OFF } }
    case 'failed':
      return { ...answer, ending: { kind: 'failed', message: action.message } }
    case 'paused':
      return { ...answer, ending: { kind: 'paused', resumesAt: action.resumesAt } }
  }
}

function asked(question: string): Answer {
  return {
    question,
    steps: [],
    pieces: [],
    sources: new Map(),
    declined: null,
    ending: { kind: 'streaming' },
  }
}

function withEvent(answer: Answer, event: AnswerEvent): Answer {
  switch (event.kind) {
    case 'step':
      return { ...answer, steps: withStep(answer.steps, event) }
    case 'text':
      return { ...answer, pieces: withText(answer.pieces, event.delta) }
    case 'citation':
      return {
        ...answer,
        pieces: [...answer.pieces, { kind: 'citation', number: event.number }],
        sources:
          event.source === null
            ? answer.sources
            : new Map([...answer.sources, [event.number, event.source]]),
      }
    case 'discard':
      // The prose so far came from turns that called tools; the citations restart at 1.
      return { ...answer, pieces: [], sources: new Map() }
    case 'declined':
      return { ...answer, declined: { reason: event.reason, suggestionId: event.suggestion_id } }
    case 'done':
      return { ...answer, ending: { kind: 'done', outcome: event.outcome } }
    case 'error':
      return event.code === 'assistant_paused'
        ? { ...answer, ending: { kind: 'paused', resumesAt: null } }
        : {
            ...answer,
            ending: { kind: 'failed', message: withRequestId(event.detail, event.request_id) },
          }
  }
}

/** A step's later status replaces its earlier one, in the place the step first took. */
function withStep(steps: readonly Step[], { step, tool, status }: Step): readonly Step[] {
  const known = steps.some((each) => each.step === step)
  return known
    ? steps.map((each) => (each.step === step ? { step, tool, status } : each))
    : [...steps, { step, tool, status }]
}

function withText(pieces: readonly Piece[], delta: string): readonly Piece[] {
  const last = pieces.at(-1)
  return last?.kind === 'text'
    ? [...pieces.slice(0, -1), { kind: 'text', text: last.text + delta }]
    : [...pieces, { kind: 'text', text: delta }]
}
