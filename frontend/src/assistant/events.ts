import { ANSWER_EVENT_KINDS } from '../api/closedSets.ts'
import type { components } from '../api/schema.ts'

export type AnswerEvent = components['schemas']['AnswerEventBody']

const KINDS: ReadonlySet<string> = new Set(ANSWER_EVENT_KINDS)
const FIELD = /^([^:]*):? ?(.*)$/

export function isAnswerEventKind(kind: unknown): kind is AnswerEvent['kind'] {
  return typeof kind === 'string' && KINDS.has(kind)
}

/** The stream broke its own format: the answer cannot be trusted past this point. */
export class InvalidStreamError extends Error {}

/**
 * An answer's events, in the order they arrive, until the stream ends or `signal` aborts. The
 * body is read here because `EventSource` cannot send a POST; the format is the HTML standard's
 * event stream (https://html.spec.whatwg.org/multipage/server-sent-events.html), whose `event`
 * field the API sets to the payload's `kind`. The fields are not checked again: the API emits
 * them from the schema this client is generated from.
 */
export async function* answerEvents(
  body: ReadableStream<Uint8Array>,
  signal: AbortSignal,
): AsyncGenerator<AnswerEvent> {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  // A stream that failed rejects its cancel too; its read already reported the failure.
  const cancel = () => void reader.cancel().then(undefined, () => undefined)
  signal.addEventListener('abort', cancel)
  let pending = ''
  let ended = false
  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) {
        ended = true
        return
      }
      const messages = (pending + decoder.decode(value, { stream: true }))
        .replaceAll('\r\n', '\n')
        .split('\n\n')
      pending = messages.pop() ?? ''
      for (const message of messages) {
        const event = parse(message)
        if (event !== null) {
          yield event
        }
      }
    }
  } finally {
    signal.removeEventListener('abort', cancel)
    if (!ended) {
      cancel()
    }
  }
}

/** The event a message carries, or null for a message without data, such as a keep-alive. */
function parse(message: string): AnswerEvent | null {
  let name = 'message'
  const data: string[] = []
  for (const line of message.split('\n')) {
    const [, field, value = ''] = FIELD.exec(line) ?? []
    if (field === 'event') {
      name = value
    } else if (field === 'data') {
      data.push(value)
    }
  }
  if (data.length === 0) {
    return null
  }
  if (!isAnswerEventKind(name)) {
    throw new InvalidStreamError(`the answer sent an event of unknown kind ${name}`)
  }
  let payload: unknown
  try {
    payload = JSON.parse(data.join('\n'))
  } catch {
    throw new InvalidStreamError(`the answer sent a ${name} event whose data is not JSON`)
  }
  if (typeof payload !== 'object' || payload === null || !('kind' in payload)) {
    throw new InvalidStreamError(`the answer sent a ${name} event without its kind`)
  }
  if (payload.kind !== name) {
    throw new InvalidStreamError(`the answer sent a ${name} event holding another kind`)
  }
  return payload as AnswerEvent
}
