import { describe, expect, it } from 'vitest'

import served from '../../public/assistant-example.json?raw'
import { API_ORIGIN, fakeApi, json, RECORDING } from '../testing.ts'
import { reduceAnswer, type Answer } from './answer.ts'
import { EXAMPLE_PATH, ExampleError, exampleLoader, parseRecording } from './recording.ts'

function replayed(text: string): Answer | null {
  const { question, events } = parseRecording(JSON.parse(text))
  return events.reduce<Answer | null>(
    (answer, { event }) => reduceAnswer(answer, { kind: 'event', event }),
    reduceAnswer(null, { kind: 'asked', question }),
  )
}

function load(body: () => Response) {
  const api = fakeApi({ [`GET ${EXAMPLE_PATH}`]: body })
  return exampleLoader(API_ORIGIN, api.fetchImpl)(new AbortController().signal)
}

describe('the served example', () => {
  it('is an answered question whose every citation opens its source', () => {
    const answer = replayed(served)

    expect(answer?.ending).toEqual({ kind: 'done', outcome: 'answered' })
    const cited = answer?.pieces.flatMap((piece) => (piece.kind === 'citation' ? [piece] : []))
    expect(cited?.length).toBeGreaterThan(0)
    for (const { number } of cited ?? []) {
      expect(answer?.sources.get(number)).toBeDefined()
    }
  })
})

describe('parseRecording', () => {
  it('keeps the question and each event with its time', () => {
    expect(parseRecording(JSON.parse(JSON.stringify(RECORDING)))).toEqual(RECORDING)
  })

  it.each([
    ['a list', [], 'the example is not a recorded answer'],
    ['no question', { events: [] }, 'the example is not a recorded answer'],
    ['no events', { question: 'q' }, 'the example is not a recorded answer'],
    [
      'an event without its time',
      { question: 'q', events: [{ event: { kind: 'done', outcome: 'answered' } }] },
      "the example's event 0 is not a timed answer event",
    ],
    [
      'an event earlier than the one before',
      {
        question: 'q',
        events: [
          { at_ms: 10, event: { kind: 'text', delta: 'a' } },
          { at_ms: 5, event: { kind: 'text', delta: 'b' } },
        ],
      },
      "the example's event 1 is not a timed answer event",
    ],
    [
      'an event of unknown kind',
      { question: 'q', events: [{ at_ms: 0, event: { kind: 'summary' } }] },
      "the example's event 0 is not a timed answer event",
    ],
  ])('refuses %s', (_, data, reason) => {
    expect(() => parseRecording(data)).toThrow(new ExampleError(reason))
  })
})

describe('exampleLoader', () => {
  it('reads the example from the site', async () => {
    await expect(load(() => json(RECORDING))).resolves.toEqual(RECORDING)
  })

  it('says which status a missing example answered', async () => {
    await expect(load(() => json({}, 404))).rejects.toThrow(
      new ExampleError('the example answered HTTP 404'),
    )
  })

  it('refuses a body that is not JSON', async () => {
    await expect(load(() => new Response('<html>'))).rejects.toThrow(
      new ExampleError('the example is not JSON'),
    )
  })
})
