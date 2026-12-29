import type { ReactNode } from 'react'

import { TOURS } from './guide/content.ts'
import { TourProvider } from './guide/TourProvider.tsx'
import { storageKey } from './guide/tourState.ts'
import { memoryStorage } from './testing.ts'

/** The tours of a browser that has seen them all, so a screen's own tests see no tour open. */
export function SeenTours({ children }: Readonly<{ children: ReactNode }>) {
  const storage = memoryStorage(Object.fromEntries(TOURS.map((tour) => [storageKey(tour), 'seen'])))
  return <TourProvider storage={storage}>{children}</TourProvider>
}
