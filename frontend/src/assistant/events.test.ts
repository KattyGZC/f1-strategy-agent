import { describe, expect, it } from 'vitest'

import { RESULT_ROW, sseMessage } from '../testing.ts'
import { answerEvents, InvalidStreamError, type AnswerEvent } from './events.ts'

// A character of two bytes, so some cuts fall inside it.
const TEXT: AnswerEvent = { kind: 'text', delta: 'Hamilton ganó desde 2.º ' }
const EVENTS: AnswerEvent[] = [
  { kind: 'step', step: 1, tool: 'find_races', status: 'running' },
  TEXT,
  { kind: 'citation', number: 1, source: RESULT_ROW },
  { kind: 'done', outcome: 'answered' },
]

function bodyOf(chunks: readonly Uint8Array[]): ReadableStream<Uint8Array> {
  return new ReadableStream({
    start(controller) {
      chunks.forEach((chunk) => controller.enqueue(chunk))
      controller.close()
    },
  })
}

function textBody(...texts: string[]) {
  const encoder = new TextEncoder()
  return bodyOf(texts.map((text) => encoder.encode(text)))
}

async function read(body: ReadableStream<Uint8Array>, signal = new AbortController().signal) {
  const events: AnswerEvent[] = []
  for await (const event of answerEvents(body, signal)) {
    events.push(event)
  }
  return events
}

describe('answerEvents', () => {
  it('reads every event in order, wherever the network splits the bytes', async () => {
    const bytes = new TextEncoder().encode(EVENTS.map(sseMessage).join(''))

    for (let cut = 1; cut < bytes.length; cut += 1) {
      const events = await read(bodyOf([bytes.slice(0, cut), bytes.slice(cut)]))
      expect(events).toEqual(EVENTS)
    }
  })

  it('reads CRLF lines, joins data lines, and skips comments and messages without data', async () => {
    const events = await read(
      textBody(
        ': ping\r\n\r\n',
        'event: text\r\ndata: {"kind":"text",\r\ndata: "delta":"Hi"}\r\n\r\n',
        'retry: 1000\n\n',
      ),
    )

    expect(events).toEqual([{ kind: 'text', delta: 'Hi' }])
  })

  it('drops a last message the stream cut before its end', async () => {
    const events = await read(textBody(sseMessage(TEXT), 'event: done\ndata: {"kind":'))

    expect(events).toEqual([TEXT])
  })

  it.each([
    [
      'event: summary\ndata: {"kind":"summary"}\n\n',
      'the answer sent an event of unknown kind summary',
    ],
    ['data: {"kind":"text","delta":"x"}\n\n', 'the answer sent an event of unknown kind message'],
    ['event: text\ndata: {"kind":\n\n', 'the answer sent a text event whose data is not JSON'],
    ['event: text\ndata: "text"\n\n', 'the answer sent a text event without its kind'],
    ['event: text\ndata: null\n\n', 'the answer sent a text event without its kind'],
    ['event: text\ndata: {"delta":"x"}\n\n', 'the answer sent a text event without its kind'],
    [
      'event: text\ndata: {"kind":"done","outcome":"answered"}\n\n',
      'the answer sent a text event holding another kind',
    ],
  ])('refuses %j', async (message, reason) => {
    await expect(read(textBody(message))).rejects.toThrow(new InvalidStreamError(reason))
  })

  it.each([
    ['an event breaks the format', 'event: summary\ndata: {"kind":"summary"}\n\n'],
    ['the reader stops early', sseMessage(TEXT)],
  ])('cancels the body when %s, so the server stops answering', async (_, message) => {
    let cancelled = false
    const body = new ReadableStream<Uint8Array>({
      start(stream) {
        stream.enqueue(new TextEncoder().encode(message))
      },
      cancel() {
        cancelled = true
      },
    })

    try {
      for await (const event of answerEvents(body, new AbortController().signal)) {
        expect(event).toEqual(TEXT)
        break
      }
    } catch (error) {
      expect(error).toBeInstanceOf(InvalidStreamError)
    }

    expect(cancelled).toBe(true)
  })

  it('reports a body that fails as the read that failed', async () => {
    const body = new ReadableStream<Uint8Array>({
      pull(stream) {
        stream.error(new TypeError('network'))
      },
    })

    await expect(read(body)).rejects.toThrow(new TypeError('network'))
  })

  it('stops reading when its signal aborts', async () => {
    const controller = new AbortController()
    const body = new ReadableStream<Uint8Array>({
      start(stream) {
        stream.enqueue(new TextEncoder().encode(sseMessage(TEXT)))
      },
    })
    const events: AnswerEvent[] = []

    for await (const event of answerEvents(body, controller.signal)) {
      events.push(event)
      controller.abort()
    }

    expect(events).toEqual([TEXT])
  })
})
