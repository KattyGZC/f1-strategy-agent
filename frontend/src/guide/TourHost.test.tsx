import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { ReactElement } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { createApiClient } from '../api/client.ts'
import { AssistantScreen } from '../assistant/AssistantScreen.tsx'
import { ReplayScreen } from '../replay/ReplayScreen.tsx'
import { ReplayView } from '../replay/ReplayView.tsx'
import { SimulatorScreen } from '../simulator/SimulatorScreen.tsx'
import {
  API_ORIGIN,
  ASSISTANT,
  ENTRY,
  fakeApi,
  fakeStreams,
  json,
  memoryStorage,
  RACE,
  RACE_MODEL,
  RECORDING,
  REPLAY,
  SESSION,
} from '../testing.ts'
import { hashOf } from '../screens.ts'
import { TOUR_SCREEN, TOUR_STEPS, TOURS, type Tour } from './content.ts'
import { TourHost } from './TourHost.tsx'
import { TourProvider } from './TourProvider.tsx'
import { tourSelector } from './tourTarget.ts'
import { storageKey } from './tourState.ts'

const API = {
  'GET /api/races': () => json([RACE]),
  'GET /api/races/9472': () => json(RACE_MODEL),
  'GET /api/sessions/9472': () => json(ENTRY),
  'GET /api/sessions': () => json([SESSION]),
  'GET /api/assistant': () => json(ASSISTANT),
}

function client() {
  return createApiClient(API_ORIGIN, fakeApi(API).fetchImpl)
}

const SCREEN_OF: Readonly<Record<Tour, () => ReactElement>> = {
  replay_picker: () => (
    <ReplayScreen
      client={client()}
      openStream={fakeStreams().open}
      onSimulate={() => {}}
      onAsk={() => {}}
    />
  ),
  replay_watch: () => (
    <ReplayView
      client={client()}
      openStream={fakeStreams().open}
      replay={REPLAY}
      entry={ENTRY}
      onLeave={() => {}}
      onSimulate={() => {}}
      onAsk={() => {}}
    />
  ),
  simulator: () => <SimulatorScreen client={client()} request={null} />,
  assistant: () => (
    <AssistantScreen client={client()} loadExample={() => Promise.resolve(RECORDING)} />
  ),
}

function renderTour(tour: Tour, storage = memoryStorage()) {
  window.location.hash = hashOf(TOUR_SCREEN[tour])
  const Screen = SCREEN_OF[tour]
  const view = render(
    <TourProvider storage={storage}>
      <Screen />
    </TourProvider>,
  )
  return { ...view, storage }
}

const card = () => screen.findByRole('alertdialog')

async function cardTitled(title: string) {
  const shown = await card()
  expect(within(shown).getByRole('heading')).toHaveTextContent(title)
  return within(shown)
}

afterEach(() => {
  vi.restoreAllMocks()
  window.location.hash = ''
})

describe('a screen tour', () => {
  it.each(TOURS)('%s opens on the first visit and walks every step in order', async (tour) => {
    const { storage } = renderTour(tour)
    const steps = TOUR_STEPS[tour]

    for (const [index, step] of steps.entries()) {
      const shown = await cardTitled(step.title)
      expect(shown.getByText(`Tour, step ${index + 1} of ${steps.length}`)).toBeInTheDocument()
      expect(shown.getByText(step.body)).toBeInTheDocument()
      fireEvent.click(
        shown.getByRole('button', { name: index === steps.length - 1 ? 'Done' : 'Next' }),
      )
    }

    expect(await screen.findByRole('button', { name: 'Take the tour' })).toHaveFocus()
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(storage.getItem(storageKey(tour))).toBe('seen')
  })

  it.each(TOURS)('%s points every step at an element its screen shows', async (tour) => {
    renderTour(tour, memoryStorage({ [storageKey(tour)]: 'seen' }))
    await screen.findByRole('button', { name: 'Take the tour' })

    for (const { target } of TOUR_STEPS[tour]) {
      if (target !== null) {
        await waitFor(() => expect(document.querySelector(tourSelector(target))).not.toBeNull())
      }
    }
  })

  it('opens again from its button once seen', async () => {
    renderTour('simulator', memoryStorage({ [storageKey('simulator')]: 'seen' }))

    fireEvent.click(await screen.findByRole('button', { name: 'Take the tour' }))

    await cardTitled('Pick a race')
  })

  it('does not open on its own once this browser has seen it', async () => {
    renderTour('simulator', memoryStorage({ [storageKey('simulator')]: 'seen' }))
    await screen.findByRole('button', { name: 'Take the tour' })
    await screen.findByRole('combobox', { name: 'Race' })

    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
  })

  it('leaves the tour open on a key other than Escape', async () => {
    renderTour('simulator')

    fireEvent.keyDown((await cardTitled('Pick a race')).getByRole('heading'), { key: 'Enter' })

    await cardTitled('Pick a race')
  })

  it('is a mistake outside a tour provider', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})

    expect(() => render(<TourHost tour="simulator" />)).toThrow(
      new Error('useTours is called outside a TourProvider'),
    )
  })

  it('shows only while its screen is open, and from the first step when it is open again', async () => {
    renderTour('simulator')
    fireEvent.click((await cardTitled('Pick a race')).getByRole('button', { name: 'Next' }))
    await cardTitled('What the model measured')

    act(() => {
      window.location.hash = hashOf('assistant')
      window.dispatchEvent(new HashChangeEvent('hashchange'))
    })
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()

    act(() => {
      window.location.hash = hashOf('simulator')
      window.dispatchEvent(new HashChangeEvent('hashchange'))
    })
    await cardTitled('Pick a race')
  })

  it('goes back a step, and has no back button on the first', async () => {
    renderTour('simulator')

    const first = await cardTitled('Pick a race')
    expect(first.queryByRole('button', { name: 'Back' })).not.toBeInTheDocument()
    fireEvent.click(first.getByRole('button', { name: 'Next' }))
    fireEvent.click(
      (await cardTitled('What the model measured')).getByRole('button', { name: 'Back' }),
    )

    await cardTitled('Pick a race')
  })

  it.each([
    [
      'the skip button',
      (shown: ReturnType<typeof within>) =>
        fireEvent.click(shown.getByRole('button', { name: 'Skip the tour' })),
    ],
    [
      'Escape',
      (shown: ReturnType<typeof within>) =>
        fireEvent.keyDown(shown.getByRole('heading'), { key: 'Escape' }),
    ],
  ] as const)('ends at once with %s, and is remembered as seen', async (_, skip) => {
    const { storage } = renderTour('simulator')

    skip(await cardTitled('Pick a race'))

    expect(await screen.findByRole('button', { name: 'Take the tour' })).toHaveFocus()
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(storage.getItem(storageKey('simulator'))).toBe('seen')
  })
})
