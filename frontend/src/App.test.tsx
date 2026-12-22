import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import { createApiClient } from './api/client.ts'
import App from './App.tsx'
import { exampleLoader } from './assistant/recording.ts'
import {
  API_ORIGIN,
  ASSISTANT,
  ENTRY,
  fakeApi,
  fakeStreams,
  json,
  RACE,
  RACE_MODEL,
  RECORDING,
  REPLAY,
  SESSION,
} from './testing.ts'

const API = {
  'GET /api/health': () => json({ status: 'ok', image_sha: 'local' }),
  'GET /api/sessions': () => json([SESSION]),
  'GET /api/races': () => json([RACE]),
  'GET /api/races/9472': () => json(RACE_MODEL),
  'GET /api/sessions/9472': () => json(ENTRY),
  'GET /api/assistant': () => json(ASSISTANT),
  'POST /api/replays': () => json(REPLAY, 201),
  'GET /assistant-example.json': () => json(RECORDING),
}

function renderApp(hash = '', routes: typeof API = API) {
  window.location.hash = hash
  const api = fakeApi(routes)
  render(
    <App
      apiClient={createApiClient(API_ORIGIN, api.fetchImpl)}
      openStream={fakeStreams().open}
      loadExample={exampleLoader(API_ORIGIN, api.fetchImpl)}
    />,
  )
  return api.requests
}

function count(requests: Request[], path: string) {
  return requests.filter((request) => new URL(request.url).pathname === path).length
}

afterEach(() => {
  window.location.hash = ''
})

describe('App', () => {
  it('renders the title, the API status and the sessions to replay', async () => {
    renderApp()

    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('F1 Strategy Agent')
    expect(await screen.findByText('API status: ok')).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Start replay' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Replay' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('tabpanel', { name: 'Replay' })).toBeVisible()
  })

  it('opens the screen its hash names, and mounts no other until it is opened', async () => {
    const requests = renderApp('#/simulator')

    expect(await screen.findByRole('heading', { name: 'Compare race strategies' })).toBeVisible()
    expect(screen.getByRole('tab', { name: 'Simulator' })).toHaveAttribute('aria-selected', 'true')
    expect(count(requests, '/api/sessions')).toBe(0)
  })

  it('opens the assistant from its hash', async () => {
    const requests = renderApp('#/assistant')

    expect(await screen.findByRole('heading', { name: 'Ask about a past race' })).toBeVisible()
    expect(screen.getByRole('tab', { name: 'Assistant' })).toHaveAttribute('aria-selected', 'true')
    expect(count(requests, '/api/races')).toBe(0)
  })

  it('keeps the replay and the simulator working while the assistant is paused', async () => {
    renderApp('#/assistant', {
      ...API,
      'GET /api/assistant': () => json({ ...ASSISTANT, state: 'paused', resumes_at: null }),
    })

    expect(await screen.findByText(RECORDING.question)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('tab', { name: 'Replay' }))
    expect(await screen.findByRole('button', { name: 'Start replay' })).toBeVisible()
    fireEvent.click(screen.getByRole('tab', { name: 'Simulator' }))
    expect(await screen.findByRole('heading', { name: 'Compare race strategies' })).toBeVisible()
  })

  it('gives every tab the panel it controls', () => {
    renderApp()

    for (const tab of screen.getAllByRole('tab')) {
      const panel = document.getElementById(tab.getAttribute('aria-controls') ?? '')
      expect(panel).toHaveAttribute('role', 'tabpanel')
      expect(panel).toHaveAttribute('aria-labelledby', tab.id)
    }
  })

  it('opens a tab in the URL, and keeps the screen it leaves as it was', async () => {
    const requests = renderApp()
    await screen.findByRole('button', { name: 'Start replay' })

    fireEvent.click(screen.getByRole('tab', { name: 'Simulator' }))

    expect(await screen.findByRole('heading', { name: 'Compare race strategies' })).toBeVisible()
    expect(window.location.hash).toBe('#/simulator')
    expect(screen.getByRole('button', { name: 'Start replay', hidden: true })).not.toBeVisible()

    fireEvent.click(screen.getByRole('tab', { name: 'Replay' }))

    expect(await screen.findByRole('button', { name: 'Start replay' })).toBeVisible()
    expect(count(requests, '/api/sessions')).toBe(1)
  })

  it("opens the Simulator on the replayed race and the Assistant from the replay's panel", async () => {
    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: 'Start replay' }))

    fireEvent.click(await screen.findByRole('button', { name: 'Simulate this race' }))

    expect(await screen.findByRole('tab', { name: 'Simulator', selected: true })).toBeVisible()
    expect(window.location.hash).toBe('#/simulator')
    expect(await screen.findByRole('combobox', { name: 'Race' })).toHaveValue(
      String(ENTRY.session_key),
    )

    fireEvent.click(screen.getByRole('tab', { name: 'Replay' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Ask the assistant' }))

    expect(await screen.findByRole('tab', { name: 'Assistant', selected: true })).toBeVisible()
    expect(window.location.hash).toBe('#/assistant')
  })

  it('moves between tabs with the arrows, Home and End, and focuses the one it opens', async () => {
    renderApp()
    const replay = screen.getByRole('tab', { name: 'Replay' })
    const simulator = screen.getByRole('tab', { name: 'Simulator' })
    expect(replay).toHaveAttribute('tabindex', '0')
    expect(simulator).toHaveAttribute('tabindex', '-1')

    expect(fireEvent.keyDown(replay, { key: 'ArrowRight' })).toBe(false)
    expect(await screen.findByRole('tab', { name: 'Simulator', selected: true })).toHaveFocus()

    fireEvent.keyDown(simulator, { key: 'Home' })
    expect(await screen.findByRole('tab', { name: 'Replay', selected: true })).toHaveFocus()

    fireEvent.keyDown(replay, { key: 'End' })
    const assistant = await screen.findByRole('tab', { name: 'Assistant', selected: true })
    expect(assistant).toHaveFocus()

    fireEvent.keyDown(assistant, { key: 'ArrowLeft' })
    expect(await screen.findByRole('tab', { name: 'Simulator', selected: true })).toHaveFocus()

    fireEvent.keyDown(simulator, { key: 'ArrowLeft' })
    expect(await screen.findByRole('tab', { name: 'Replay', selected: true })).toHaveFocus()

    expect(fireEvent.keyDown(replay, { key: 'a' })).toBe(true)
    expect(replay).toHaveAttribute('aria-selected', 'true')
    expect(window.location.hash).toBe('#/replay')
  })
})
