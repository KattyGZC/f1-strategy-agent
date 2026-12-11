import { isAnswerEventKind, type AnswerEvent } from './events.ts'

export interface TimedEvent {
  /** When the event arrived, in milliseconds after the question was sent. */
  at_ms: number
  event: AnswerEvent
}

/** A real answer's stream, recorded once and served as a static file (spec, open question 7). */
export interface Recording {
  question: string
  events: readonly TimedEvent[]
}

export type LoadExample = (signal: AbortSignal) => Promise<Recording>

export const EXAMPLE_PATH = '/assistant-example.json'

/** The example could not be read: the tab shows the paused notice without it. */
export class ExampleError extends Error {}

export function exampleLoader(origin: string, fetchImpl: typeof fetch = globalThis.fetch) {
  return async (signal: AbortSignal): Promise<Recording> => {
    const response = await fetchImpl(new Request(new URL(EXAMPLE_PATH, origin), { signal }))
    if (!response.ok) {
      throw new ExampleError(`the example answered HTTP ${response.status}`)
    }
    const data: unknown = await response.json().catch(() => {
      throw new ExampleError('the example is not JSON')
    })
    return parseRecording(data)
  }
}

/**
 * The recording a file holds, its events in the order they arrived. An event's fields past its
 * kind are not checked again, as on the stream (`answerEvents`): the file is a recorded stream.
 */
export function parseRecording(data: unknown): Recording {
  if (!isObject(data) || typeof data.question !== 'string' || !Array.isArray(data.events)) {
    throw new ExampleError('the example is not a recorded answer')
  }
  const events: TimedEvent[] = []
  for (const [index, entry] of (data.events as unknown[]).entries()) {
    const previousMs = events.at(-1)?.at_ms ?? 0
    if (
      !isObject(entry) ||
      typeof entry.at_ms !== 'number' ||
      entry.at_ms < previousMs ||
      !isObject(entry.event) ||
      !isAnswerEventKind(entry.event.kind)
    ) {
      throw new ExampleError(`the example's event ${index} is not a timed answer event`)
    }
    events.push({ at_ms: entry.at_ms, event: entry.event as AnswerEvent })
  }
  return { question: data.question, events }
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}
