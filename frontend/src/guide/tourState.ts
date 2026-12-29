import { createContext, useContext } from 'react'

import { TOURS, type Tour } from './content.ts'

export interface TourState {
  /** A tour is seen once it has opened; a seen tour no longer opens on its own. */
  readonly seen: ReadonlySet<Tour>
  readonly running: Tour | null
}

type TourAction =
  { type: 'start'; tour: Tour } | { type: 'end' } | { type: 'ask_again'; tours: readonly Tour[] }

export function tourReducer(state: TourState, action: TourAction): TourState {
  switch (action.type) {
    case 'start':
      return { seen: new Set([...state.seen, action.tour]), running: action.tour }
    case 'end':
      return { ...state, running: null }
    case 'ask_again':
      return {
        seen: new Set([...state.seen].filter((tour) => !action.tours.includes(tour))),
        running: null,
      }
  }
}

const SEEN = 'seen'

export const storageKey = (tour: Tour) => `f1-strategy-agent.tour.${tour}`

export function loadSeen(storage: Storage): ReadonlySet<Tour> {
  return new Set(TOURS.filter((tour) => storage.getItem(storageKey(tour)) === SEEN))
}

export function saveSeen(storage: Storage, seen: ReadonlySet<Tour>): void {
  for (const tour of TOURS) {
    if (seen.has(tour)) {
      storage.setItem(storageKey(tour), SEEN)
    } else {
      storage.removeItem(storageKey(tour))
    }
  }
}

export interface Tours {
  readonly running: Tour | null
  isSeen(tour: Tour): boolean
  start(tour: Tour): void
  end(): void
  /** Forgets that these tours were seen, so each opens again where its screen is shown. */
  askAgain(tours: readonly Tour[]): void
}

export const ToursContext = createContext<Tours | null>(null)

export function useTours(): Tours {
  const tours = useContext(ToursContext)
  if (tours === null) {
    throw new Error('useTours is called outside a TourProvider')
  }
  return tours
}
