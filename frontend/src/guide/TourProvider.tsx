import { useEffect, useMemo, useReducer, type ReactNode } from 'react'

import { loadSeen, saveSeen, ToursContext, tourReducer, type Tours } from './tourState.ts'

/** The tours of the app, and which of them this browser has seen, kept in `storage`. */
export function TourProvider({
  storage,
  children,
}: Readonly<{ storage: Storage; children: ReactNode }>) {
  const [state, dispatch] = useReducer(tourReducer, storage, (from) => ({
    seen: loadSeen(from),
    running: null,
  }))

  useEffect(() => saveSeen(storage, state.seen), [storage, state.seen])

  const tours = useMemo<Tours>(
    () => ({
      running: state.running,
      isSeen: (tour) => state.seen.has(tour),
      start: (tour) => dispatch({ type: 'start', tour }),
      end: () => dispatch({ type: 'end' }),
      askAgain: (asked) => dispatch({ type: 'ask_again', tours: asked }),
    }),
    [state.running, state.seen],
  )

  return <ToursContext value={tours}>{children}</ToursContext>
}
