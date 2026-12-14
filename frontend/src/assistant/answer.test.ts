import { describe, expect, it } from 'vitest'

import { RESULT_ROW } from '../testing.ts'
import { CUT_OFF, reduceAnswer, type Answer, type AnswerAction } from './answer.ts'
import type { AnswerEvent } from './events.ts'

const QUESTION = 'Who won at Silverstone in 2024?'

function fold(...events: AnswerEvent[]): Answer | null {
  return [
    { kind: 'asked', question: QUESTION } as const,
    ...events.map((event): AnswerAction => ({ kind: 'event', event })),
  ].reduce<Answer | null>(reduceAnswer, null)
}

const STREAMING: Answer = {
  question: QUESTION,
  steps: [],
  pieces: [],
  sources: new Map(),
  declined: null,
  ending: { kind: 'streaming' },
}

describe('reduceAnswer', () => {
  it('starts an empty answer for the question asked, dropping the one before', () => {
    const before = fold({ kind: 'text', delta: 'Old' })

    expect(reduceAnswer(before, { kind: 'asked', question: QUESTION })).toEqual(STREAMING)
  })

  it('keeps each step in the place it first took, with its latest status', () => {
    const answer = fold(
      { kind: 'step', step: 1, tool: 'find_races', status: 'running' },
      { kind: 'step', step: 2, tool: 'race_results', status: 'running' },
      { kind: 'step', step: 1, tool: 'find_races', status: 'done' },
      { kind: 'step', step: 2, tool: 'race_results', status: 'empty' },
    )

    expect(answer?.steps).toEqual([
      { step: 1, tool: 'find_races', status: 'done' },
      { step: 2, tool: 'race_results', status: 'empty' },
    ])
  })

  it('joins text that arrives in pieces, and puts each citation where it arrived', () => {
    const answer = fold(
      { kind: 'text', delta: 'Hamilton ' },
      { kind: 'text', delta: 'won' },
      { kind: 'citation', number: 1, source: RESULT_ROW },
      { kind: 'text', delta: ' from P2.' },
      { kind: 'citation', number: 1, source: null },
    )

    expect(answer?.pieces).toEqual([
      { kind: 'text', text: 'Hamilton won' },
      { kind: 'citation', number: 1 },
      { kind: 'text', text: ' from P2.' },
      { kind: 'citation', number: 1 },
    ])
    expect(answer?.sources).toEqual(new Map([[1, RESULT_ROW]]))
  })

  it('drops the prose and its sources on a discard, keeping the steps', () => {
    const step = { kind: 'step', step: 1, tool: 'race_results', status: 'done' } as const
    const answer = fold(
      { kind: 'text', delta: 'Let me check the results.' },
      { kind: 'citation', number: 1, source: RESULT_ROW },
      { kind: 'discard' },
      step,
      { kind: 'text', delta: 'Hamilton won.' },
    )

    expect(answer).toEqual({
      ...STREAMING,
      steps: [{ step: 1, tool: 'race_results', status: 'done' }],
      pieces: [{ kind: 'text', text: 'Hamilton won.' }],
    })
  })

  it('ends answered, or declined with its reason', () => {
    expect(fold({ kind: 'done', outcome: 'answered' })).toEqual({
      ...STREAMING,
      ending: { kind: 'done', outcome: 'answered' },
    })
    expect(
      fold(
        { kind: 'declined', reason: 'future_race', suggestion_id: 'silverstone_winner' },
        { kind: 'done', outcome: 'declined' },
      ),
    ).toEqual({
      ...STREAMING,
      declined: { reason: 'future_race', suggestionId: 'silverstone_winner' },
      ending: { kind: 'done', outcome: 'declined' },
    })
  })

  it('ends failed with the error event and its request id, keeping what arrived', () => {
    const answer = fold(
      { kind: 'text', delta: 'Hamilton' },
      { kind: 'error', code: 'answer_timeout', detail: 'too slow', request_id: 'req-1' },
    )

    expect(answer).toEqual({
      ...STREAMING,
      pieces: [{ kind: 'text', text: 'Hamilton' }],
      ending: { kind: 'failed', message: 'too slow (request req-1)' },
    })
  })

  it('ends paused, with no time to resume, when the spend limit of the provider stops it', () => {
    const answer = fold(
      { kind: 'text', delta: 'Hamilton' },
      { kind: 'error', code: 'assistant_paused', detail: 'paused', request_id: 'req-2' },
    )

    expect(answer?.ending).toEqual({ kind: 'paused', resumesAt: null })
  })

  it('ends paused until the time a refused request names', () => {
    const resumesAt = '2026-12-11T00:00:00Z'

    expect(reduceAnswer(fold(), { kind: 'paused', resumesAt })?.ending).toEqual({
      kind: 'paused',
      resumesAt,
    })
  })

  it('ends failed when the stream ends before done or error', () => {
    expect(reduceAnswer(fold(), { kind: 'ended' })?.ending).toEqual({
      kind: 'failed',
      message: CUT_OFF,
    })
  })

  it('ends failed with the message of a request that failed', () => {
    expect(reduceAnswer(fold(), { kind: 'failed', message: 'down' })?.ending).toEqual({
      kind: 'failed',
      message: 'down',
    })
  })

  it('ignores whatever arrives after the answer ended', () => {
    const done = fold({ kind: 'done', outcome: 'answered' })

    expect(reduceAnswer(done, { kind: 'event', event: { kind: 'text', delta: 'More' } })).toBe(done)
    expect(reduceAnswer(done, { kind: 'ended' })).toBe(done)
    expect(reduceAnswer(done, { kind: 'failed', message: 'late' })).toBe(done)
  })

  it('ignores whatever arrives before a question was asked', () => {
    expect(reduceAnswer(null, { kind: 'ended' })).toBeNull()
  })
})
