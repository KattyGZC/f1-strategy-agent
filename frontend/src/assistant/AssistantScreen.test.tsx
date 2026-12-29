import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { createApiClient } from '../api/client.ts'
import { SeenTours } from '../testTours.tsx'
import type { components } from '../api/schema.ts'
import {
  abortable,
  answerStream,
  API_ORIGIN,
  ASSISTANT,
  fakeApi,
  json,
  ONE_STOP,
  RECORDING,
  REJECTED,
  RESULT_ROW,
  SUGGESTION,
  TWO_STOPS,
  type Route,
} from '../testing.ts'
import { CUT_OFF } from './answer.ts'
import { AssistantScreen } from './AssistantScreen.tsx'
import { ExampleError, type LoadExample } from './recording.ts'

type ErrorCode = components['schemas']['ErrorCode']

const PAUSED = { ...ASSISTANT, state: 'paused', resumes_at: '2026-12-11T00:00:00Z' } as const
const PAUSED_NOTICE = 'The assistant is paused until its budget resets.'
const EXAMPLE_INTRO =
  'Meanwhile, here is an example answer, recorded earlier and replayed as it arrived.'

function renderScreen(
  routes: Record<string, Route>,
  loadExample: LoadExample = () => Promise.resolve(RECORDING),
) {
  const api = fakeApi({ 'GET /api/assistant': () => json(ASSISTANT), ...routes })
  const view = render(
    <AssistantScreen
      client={createApiClient(API_ORIGIN, api.fetchImpl)}
      loadExample={loadExample}
    />,
    { wrapper: SeenTours },
  )
  return { requests: api.requests, unmount: view.unmount }
}

/** Moves the faked clock on, and lets what it set off render. */
async function after(ms: number) {
  await act(() => vi.advanceTimersByTimeAsync(ms))
}

afterEach(() => {
  vi.useRealTimers()
})

async function askTheSuggestion() {
  fireEvent.click(await screen.findByRole('button', { name: SUGGESTION.question }))
}

function answer() {
  return within(screen.getByRole('region', { name: 'Answer' }))
}

async function failure() {
  return within(screen.getByRole('region', { name: 'Answer' })).findByRole('alert')
}

describe('AssistantScreen', () => {
  it('offers the suggestions and a question box that holds the API limit', async () => {
    renderScreen({})

    const box = await screen.findByRole('textbox', { name: 'Your question' })
    const suggestions = within(screen.getByRole('group', { name: 'Suggested questions' }))

    expect(suggestions.getAllByRole('button').map((button) => button.textContent)).toEqual(
      ASSISTANT.suggestions.map((suggestion) => suggestion.question),
    )
    expect(box).toHaveAttribute('maxLength', '500')
    expect(box).toHaveAccessibleDescription('0 / 500')
    expect(screen.getByRole('button', { name: 'Ask' })).toBeDisabled()
    expect(
      screen.getByText(
        'Your question is sent to the model providers to be answered, and is stored nowhere.',
      ),
    ).toBeInTheDocument()
  })

  it.each([
    ['disabled', 'The assistant is turned off on this server.'],
    ['available', 'The assistant cannot take a question right now.'],
  ] as const)('shows a %s assistant as a notice, with no question box', async (state, notice) => {
    const loadExample = vi.fn<LoadExample>()
    renderScreen(
      { 'GET /api/assistant': () => json({ ...ASSISTANT, state, question_max_chars: null }) },
      loadExample,
    )

    expect(await screen.findByText(notice)).toBeInTheDocument()
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
    expect(loadExample).not.toHaveBeenCalled()
  })

  it('shows a paused assistant with the day it resumes, and replays the example on time', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    renderScreen({ 'GET /api/assistant': () => json({ ...PAUSED, question_max_chars: null }) })
    await after(0)

    expect(screen.getByText(PAUSED_NOTICE, { exact: false })).toHaveTextContent(
      `${PAUSED_NOTICE} It takes questions again on 11 Dec 2026 (UTC).`,
    )
    expect(screen.getByText(EXAMPLE_INTRO)).toBeInTheDocument()
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
    expect(answer().getByText(RECORDING.question)).toBeInTheDocument()
    expect(answer().queryByRole('listitem')).not.toBeInTheDocument()

    await after(0)
    expect(answer().getByRole('listitem')).toHaveTextContent('Running')

    await after(1499)
    expect(answer().getByRole('listitem')).toHaveTextContent('Done')
    expect(answer().queryByText('Hamilton won')).not.toBeInTheDocument()

    await after(1)
    expect(answer().getByText('Hamilton won')).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Answer' })).toHaveAttribute('aria-busy', 'true')

    await after(500)
    expect(screen.getByRole('region', { name: 'Answer' })).toHaveAttribute('aria-busy', 'false')
    fireEvent.click(answer().getByRole('button', { name: 'Source 1' }))
    expect(screen.getByRole('complementary', { name: 'Source 1' })).toBeInTheDocument()
  })

  it('keeps the paused notice when the example cannot be loaded', async () => {
    renderScreen({ 'GET /api/assistant': () => json(PAUSED) }, () =>
      Promise.reject(new ExampleError('the example answered HTTP 404')),
    )

    expect(
      await screen.findByText('The example could not be loaded: the example answered HTTP 404'),
    ).toBeInTheDocument()
    expect(screen.getByText(PAUSED_NOTICE, { exact: false })).toBeInTheDocument()
  })

  it('says the example is unreachable when its request fails', async () => {
    renderScreen({ 'GET /api/assistant': () => json(PAUSED) }, () =>
      Promise.reject(new TypeError('offline')),
    )

    expect(
      await screen.findByText('The example could not be loaded: the example is unreachable'),
    ).toBeInTheDocument()
  })

  it('stops the example when the screen goes away', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    let signal: AbortSignal | undefined
    const { unmount } = renderScreen({ 'GET /api/assistant': () => json(PAUSED) }, (given) => {
      signal = given
      return Promise.resolve(RECORDING)
    })
    await after(0)

    unmount()

    expect(signal?.aborted).toBe(true)
    expect(vi.getTimerCount()).toBe(0)
  })

  it('says why it could not read the status', async () => {
    renderScreen({
      'GET /api/assistant': () =>
        json({ detail: 'boom', code: 'internal_error', request_id: 'r' }, 500),
    })

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not reach the assistant: boom',
    )
  })

  it('says the API is unreachable when the status request fails', async () => {
    renderScreen({ 'GET /api/assistant': () => Promise.reject(new TypeError('offline')) })

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not reach the assistant: the API is unreachable',
    )
  })

  it('asks a typed question, trimmed, and counts its characters', async () => {
    const stream = answerStream()
    const { requests } = renderScreen({ 'POST /api/answers': stream.route })
    const box = await screen.findByRole('textbox', { name: 'Your question' })

    fireEvent.change(box, { target: { value: '  Who won?  ' } })
    expect(box).toHaveAccessibleDescription('12 / 500')
    fireEvent.click(screen.getByRole('button', { name: 'Ask' }))

    expect(await answer().findByText('Who won?')).toBeInTheDocument()
    expect(await requests.at(-1)?.json()).toEqual({ question: 'Who won?' })
  })

  it('does not ask a question of blanks', async () => {
    renderScreen({})
    const box = await screen.findByRole('textbox', { name: 'Your question' })

    fireEvent.change(box, { target: { value: '   ' } })

    expect(screen.getByRole('button', { name: 'Ask' })).toBeDisabled()
  })

  it('streams the steps and the prose of the suggestion it was tapped for', async () => {
    const stream = answerStream()
    const { requests } = renderScreen({ 'POST /api/answers': stream.route })

    await askTheSuggestion()

    expect(await answer().findByText('Thinking...')).toBeInTheDocument()
    expect(await requests.at(-1)?.json()).toEqual({ question: SUGGESTION.question })
    expect(screen.getByRole('button', { name: 'Ask' })).toBeDisabled()
    expect(screen.getByRole('button', { name: SUGGESTION.question })).toBeDisabled()
    expect(screen.getByRole('textbox', { name: 'Your question' })).toHaveValue(SUGGESTION.question)

    stream.send({ kind: 'step', step: 1, tool: 'find_races', status: 'running' })
    const steps = within(await answer().findByRole('list', { name: 'Steps' }))
    expect(steps.getByRole('listitem')).toHaveTextContent('Finding the raceRunning')

    stream.send(
      { kind: 'step', step: 1, tool: 'find_races', status: 'done' },
      { kind: 'step', step: 2, tool: 'race_results', status: 'running' },
      { kind: 'text', delta: 'Hamilton **won' },
    )
    expect(await answer().findByText('Hamilton **won')).toBeInTheDocument()
    expect(steps.getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      'Finding the raceDone',
      'Reading the classification and the gridRunning',
    ])
    expect(answer().queryByText('Thinking...')).not.toBeInTheDocument()

    stream.send({ kind: 'text', delta: '** from P2.\n\n- Norris third' })
    expect((await answer().findByText('won')).tagName).toBe('STRONG')
    expect(answer().getByText('Hamilton', { exact: false }).tagName).toBe('P')
    expect(answer().getByText('Norris third').tagName).toBe('LI')

    stream.send({ kind: 'done', outcome: 'answered' })
    stream.end()
    expect(await screen.findByRole('button', { name: 'Ask' })).toBeEnabled()
    expect(screen.getByRole('region', { name: 'Answer' })).toHaveAttribute('aria-busy', 'false')
    expect(answer().queryByRole('alert')).not.toBeInTheDocument()
  })

  it('opens the row a citation names, and closes it', async () => {
    const stream = answerStream()
    renderScreen({ 'POST /api/answers': stream.route })
    await askTheSuggestion()

    stream.send(
      { kind: 'text', delta: 'Hamilton won' },
      { kind: 'citation', number: 1, source: RESULT_ROW },
      { kind: 'text', delta: ' and started second' },
      { kind: 'citation', number: 1, source: null },
      { kind: 'done', outcome: 'answered' },
    )
    const [first, again] = await answer().findAllByRole('button', { name: 'Source 1' })
    if (first === undefined || again === undefined) {
      throw new Error('both citations of source 1 should be buttons')
    }
    fireEvent.click(again)

    const panel = within(screen.getByRole('complementary', { name: 'Source 1' }))
    expect(first).toHaveAttribute('aria-pressed', 'true')
    expect(panel.getByRole('heading')).toHaveTextContent('Classification')
    expect(panel.getByText('2024 British Grand Prix, session 9558')).toBeInTheDocument()
    expect(
      panel.getAllByRole('term').map((term) => [term.textContent, term.nextSibling?.textContent]),
    ).toEqual([
      ['driver_number', '44'],
      ['full_name', 'Lewis HAMILTON'],
      ['team_name', 'Mercedes'],
      ['position', '1'],
      ['gap_to_leader_s', '-'],
      ['dnf', 'no'],
    ])

    fireEvent.click(panel.getByRole('button', { name: 'Close' }))
    expect(screen.queryByRole('complementary')).not.toBeInTheDocument()
    expect(first).toHaveAttribute('aria-pressed', 'false')
  })

  it('opens another citation in place of the one open', async () => {
    const stream = answerStream()
    renderScreen({ 'POST /api/answers': stream.route })
    await askTheSuggestion()

    stream.send(
      { kind: 'text', delta: 'Silverstone' },
      {
        kind: 'citation',
        number: 1,
        source: {
          ...RESULT_ROW,
          table: 'session',
          key: {},
          values: { session_name: 'Race', calibrated: true },
        },
      },
      { kind: 'text', delta: ', won by Hamilton' },
      { kind: 'citation', number: 2, source: RESULT_ROW },
      { kind: 'done', outcome: 'answered' },
    )
    fireEvent.click(await answer().findByRole('button', { name: 'Source 1' }))
    const race = within(screen.getByRole('complementary', { name: 'Source 1' }))
    expect(race.getByRole('heading')).toHaveTextContent('Race')
    expect(race.getByText('calibrated').nextSibling).toHaveTextContent('yes')

    fireEvent.click(answer().getByRole('button', { name: 'Source 2' }))

    expect(screen.getAllByRole('complementary')).toHaveLength(1)
    expect(screen.getByRole('complementary', { name: 'Source 2' })).toBeInTheDocument()
  })

  it('opens a cited simulation with the strategies asked for and the simulator answer', async () => {
    const stream = answerStream()
    renderScreen({ 'POST /api/answers': stream.route })
    await askTheSuggestion()
    const source: components['schemas']['SimulationSourceBody'] = {
      kind: 'simulation',
      session_key: 9472,
      meeting_name: 'Bahrain Grand Prix',
      year: 2024,
      driver_number: null,
      strategies: [
        [
          { compound: 'SOFT', laps: 2, tyre_age_at_start_laps: 0 },
          { compound: 'HARD', laps: 2, tyre_age_at_start_laps: 3 },
        ],
        [{ compound: 'MEDIUM', laps: 4, tyre_age_at_start_laps: 0 }],
      ],
      results: [ONE_STOP, REJECTED],
      not_modelled: ['wind'],
    }

    stream.send(
      { kind: 'text', delta: 'One stop is predicted to work' },
      { kind: 'citation', number: 1, source },
      { kind: 'done', outcome: 'answered' },
    )
    fireEvent.click(await answer().findByRole('button', { name: 'Source 1' }))

    const panel = within(screen.getByRole('complementary', { name: 'Source 1' }))
    expect(panel.getByRole('heading', { level: 3, name: 'Simulation' })).toBeInTheDocument()
    expect(
      panel.getByText('2024 Bahrain Grand Prix, session 9472, for the average car'),
    ).toBeInTheDocument()
    expect(
      within(panel.getByRole('list', { name: 'Strategies asked for' }))
        .getAllByRole('listitem')
        .map((item) => item.textContent),
    ).toEqual([
      'Strategy 1: Soft for 2 laps (new), then Hard for 2 laps (3 laps old)',
      'Strategy 2: Medium for 4 laps (new)',
    ])
    expect(panel.getByRole('article', { name: 'Strategy 1' })).toHaveTextContent('+17.135')
    expect(panel.getByRole('article', { name: 'Strategy 2' })).toHaveTextContent(
      'The race did not calibrate this compound',
    )
    expect(panel.getByRole('complementary', { name: 'Not modelled' })).toHaveTextContent('Wind')
  })

  it('names the car a cited simulation ran for', async () => {
    const stream = answerStream()
    renderScreen({ 'POST /api/answers': stream.route })
    await askTheSuggestion()

    stream.send(
      { kind: 'text', delta: 'Leclerc' },
      {
        kind: 'citation',
        number: 1,
        source: {
          kind: 'simulation',
          session_key: 9472,
          meeting_name: 'Bahrain Grand Prix',
          year: 2024,
          driver_number: 16,
          strategies: [[{ compound: 'HARD', laps: 4, tyre_age_at_start_laps: 0 }]],
          results: [TWO_STOPS],
          not_modelled: [],
        },
      },
    )
    fireEvent.click(await answer().findByRole('button', { name: 'Source 1' }))

    expect(
      screen.getByText('2024 Bahrain Grand Prix, session 9472, for car 16'),
    ).toBeInTheDocument()
  })

  it('opens a cited article as its excerpt and a link to its page of the FIA PDF', async () => {
    const stream = answerStream()
    renderScreen({ 'POST /api/answers': stream.route })
    await askTheSuggestion()
    const source: components['schemas']['ArticleSourceBody'] = {
      kind: 'article',
      season: 2024,
      document: 'sporting',
      issue: 6,
      revision: 2,
      issue_date: '2024-04-30',
      number: '30.5',
      part: 2,
      title: 'SUPPLY OF TYRES',
      page: 27,
      excerpt: 'Each driver must use at least two different specifications…',
      url: 'https://www.fia.com/sites/default/files/issue_6_v2.pdf#page=27',
    }

    stream.send(
      { kind: 'text', delta: 'Two compounds are required' },
      { kind: 'citation', number: 1, source },
      { kind: 'done', outcome: 'answered' },
    )
    fireEvent.click(await answer().findByRole('button', { name: 'Source 1' }))

    const panel = within(screen.getByRole('complementary', { name: 'Source 1' }))
    expect(
      panel.getByRole('heading', { level: 3, name: 'Article 30.5, part 2' }),
    ).toBeInTheDocument()
    expect(
      panel.getByText('SUPPLY OF TYRES, 2024 Sporting Regulations, Issue 6 V2 of 2024-04-30'),
    ).toBeInTheDocument()
    expect(
      panel.getByText('Each driver must use at least two different specifications…'),
    ).toBeInTheDocument()
    const link = panel.getByRole('link', { name: "Page 27 of the FIA's PDF" })
    expect(link).toHaveAttribute('href', source.url)
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
  })

  it('names the first part of a 2026 article without a part or a revision', async () => {
    const stream = answerStream()
    renderScreen({ 'POST /api/answers': stream.route })
    await askTheSuggestion()

    stream.send(
      { kind: 'text', delta: 'The safety car' },
      {
        kind: 'citation',
        number: 1,
        source: {
          kind: 'article',
          season: 2026,
          document: 'sporting_section_b',
          issue: 9,
          revision: 1,
          issue_date: '2026-10-01',
          number: 'B5.13.1',
          part: 1,
          title: 'Safety Car (SC)',
          page: 58,
          excerpt: 'The safety car will be driven by an experienced circuit driver.',
          url: 'https://www.fia.com/system/files/documents/iss_09.pdf#page=58',
        },
      },
    )
    fireEvent.click(await answer().findByRole('button', { name: 'Source 1' }))

    const panel = within(screen.getByRole('complementary', { name: 'Source 1' }))
    expect(panel.getByRole('heading', { level: 3, name: 'Article B5.13.1' })).toBeInTheDocument()
    expect(
      panel.getByText(
        'Safety Car (SC), 2026 Regulations, Section B [Sporting], Issue 9 of 2026-10-01',
      ),
    ).toBeInTheDocument()
  })

  it('shows a citation whose source never arrived as its number, with nothing to open', async () => {
    const stream = answerStream()
    renderScreen({ 'POST /api/answers': stream.route })
    await askTheSuggestion()

    stream.send(
      { kind: 'text', delta: 'Hamilton won' },
      { kind: 'citation', number: 2, source: null },
    )

    expect(await answer().findByText('[2]')).toBeInTheDocument()
    expect(answer().queryByRole('button')).not.toBeInTheDocument()
  })

  it('keeps text that looks like HTML or a link as the plain text it is', async () => {
    const stream = answerStream()
    renderScreen({ 'POST /api/answers': stream.route })
    await askTheSuggestion()
    const typed =
      '<img src=x onerror="alert(1)"> <a href="https://example.com">here</a> [won](https://x.y)'

    stream.send({ kind: 'text', delta: typed }, { kind: 'done', outcome: 'answered' })

    const prose = await answer().findByText(typed)
    expect(prose.tagName).toBe('P')
    expect(prose.childElementCount).toBe(0)
    expect(answer().queryByRole('link')).not.toBeInTheDocument()
    expect(answer().queryByRole('img')).not.toBeInTheDocument()
  })

  it('says why a question was declined, and asks the question it offers with one tap', async () => {
    const declined = answerStream()
    const offered = answerStream()
    const routes = [declined.route, offered.route]
    const { requests } = renderScreen({
      'POST /api/answers': (request) => (routes.shift() ?? abortable)(request),
    })
    await askTheSuggestion()

    declined.send(
      { kind: 'step', step: 1, tool: 'decline_question', status: 'running' },
      { kind: 'declined', reason: 'live_data', suggestion_id: 'norris_monza_stops' },
      { kind: 'done', outcome: 'declined' },
    )

    expect(await answer().findByText('Only past races are loaded, not live data.')).toBeVisible()
    expect(answer().getByRole('listitem')).toHaveTextContent('Checking the question is in scope')
    const offer = ASSISTANT.suggestions[1]?.question ?? ''
    fireEvent.click(answer().getByRole('button', { name: offer }))

    expect(await answer().findByText(offer)).toHaveClass('answer-question')
    expect(await requests.at(-1)?.json()).toEqual({ question: offer })
  })

  it('offers nothing when the declined question names a suggestion it does not know', async () => {
    const stream = answerStream()
    renderScreen({
      'GET /api/assistant': () => json({ ...ASSISTANT, suggestions: [SUGGESTION] }),
      'POST /api/answers': stream.route,
    })
    await askTheSuggestion()

    stream.send(
      { kind: 'declined', reason: 'other', suggestion_id: 'two_compounds_rule' },
      { kind: 'done', outcome: 'declined' },
    )

    await answer().findByText('That is outside what this assistant can answer from its data.')
    expect(answer().queryByRole('button')).not.toBeInTheDocument()
  })

  it('turns to the paused notice and the example when the spend limit stops an answer', async () => {
    const stream = answerStream()
    renderScreen({ 'POST /api/answers': stream.route })
    await askTheSuggestion()

    stream.send(
      { kind: 'text', delta: 'Hamilton' },
      { kind: 'error', code: 'assistant_paused', detail: 'paused', request_id: 'req-3' },
    )

    expect(await screen.findByText(PAUSED_NOTICE)).toBeInTheDocument()
    expect(await screen.findByText(RECORDING.question)).toHaveClass('answer-question')
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
  })

  it('turns to the paused notice when the question is refused as paused', async () => {
    renderScreen({
      'POST /api/answers': () =>
        json(
          {
            detail: 'paused',
            code: 'assistant_paused',
            request_id: 'req-4',
            resumes_at: '2027-01-01T00:00:00Z',
          },
          503,
        ),
    })
    await askTheSuggestion()

    expect(
      await screen.findByText(`${PAUSED_NOTICE} It takes questions again on 1 Jan 2027 (UTC).`),
    ).toBeInTheDocument()
    expect(await screen.findByText(RECORDING.question)).toHaveClass('answer-question')
  })

  it.each<ErrorCode>([
    'answer_timeout',
    'tool_rounds_exceeded',
    'answer_too_long',
    'model_unavailable',
    'model_refused',
    'internal_error',
  ])('ends on a %s error with its message, keeping the prose before it', async (code) => {
    const stream = answerStream()
    renderScreen({ 'POST /api/answers': stream.route })
    await askTheSuggestion()

    stream.send(
      { kind: 'text', delta: 'Hamilton won' },
      { kind: 'error', code, detail: `the ${code} detail`, request_id: 'req-7' },
    )

    expect(await failure()).toHaveTextContent(
      `The answer stopped: the ${code} detail (request req-7)`,
    )
    expect(answer().getByText('Hamilton won')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Ask' })).toBeEnabled()
  })

  it.each([
    [503, 'assistant_busy', 'too many answers at once'],
    [422, 'invalid_request', 'the question is too long'],
  ])('shows an HTTP %i refusal before the stream with its detail', async (status, code, detail) => {
    renderScreen({
      'POST /api/answers': () => json({ detail, code, request_id: 'req-9', errors: [] }, status),
    })
    await askTheSuggestion()

    expect(await failure()).toHaveTextContent(`The answer stopped: ${detail}`)
  })

  it('says the API is unreachable when the question cannot be sent', async () => {
    renderScreen({ 'POST /api/answers': () => Promise.reject(new TypeError('offline')) })
    await askTheSuggestion()

    expect(await failure()).toHaveTextContent('The answer stopped: the API is unreachable')
  })

  it('says the answer was cut off when the stream ends before its last event', async () => {
    const stream = answerStream()
    renderScreen({ 'POST /api/answers': stream.route })
    await askTheSuggestion()

    stream.send({ kind: 'text', delta: 'Hamilton' })
    stream.end()

    expect(await failure()).toHaveTextContent(`The answer stopped: ${CUT_OFF}`)
  })

  it('stops at an event that breaks the stream format', async () => {
    const stream = answerStream()
    renderScreen({ 'POST /api/answers': stream.route })
    await askTheSuggestion()

    stream.write('event: summary\ndata: {"kind":"summary"}\n\n')

    expect(await failure()).toHaveTextContent(
      'The answer stopped: the answer sent an event of unknown kind summary',
    )
  })

  it('answers the next question in place of the last one, with its source closed', async () => {
    const first = answerStream()
    const second = answerStream()
    const routes = [first.route, second.route]
    const { requests } = renderScreen({
      'POST /api/answers': (request) => (routes.shift() ?? abortable)(request),
    })
    await askTheSuggestion()
    first.send(
      { kind: 'text', delta: 'Old answer' },
      { kind: 'citation', number: 1, source: RESULT_ROW },
      { kind: 'done', outcome: 'answered' },
    )
    fireEvent.click(await answer().findByRole('button', { name: 'Source 1' }))
    expect(screen.getByRole('complementary', { name: 'Source 1' })).toBeInTheDocument()

    const box = screen.getByRole('textbox', { name: 'Your question' })
    fireEvent.change(box, { target: { value: 'Who started on pole?' } })
    fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
    second.send({ kind: 'text', delta: 'New answer' })

    expect(await answer().findByText('New answer')).toBeInTheDocument()
    expect(answer().queryByText('Old answer')).not.toBeInTheDocument()
    expect(screen.queryByRole('complementary')).not.toBeInTheDocument()
    expect(await requests.at(-1)?.json()).toEqual({ question: 'Who started on pole?' })
  })

  it('cancels the answer still streaming when the screen goes away', async () => {
    const { requests, unmount } = renderScreen({ 'POST /api/answers': abortable })
    await askTheSuggestion()
    await answer().findByText('Thinking...')

    unmount()

    expect(requests.at(-1)?.signal.aborted).toBe(true)
  })
})
