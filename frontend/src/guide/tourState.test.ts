import { describe, expect, it } from 'vitest'

import { memoryStorage } from '../testing.ts'
import { loadSeen, saveSeen, storageKey, tourReducer, type TourState } from './tourState.ts'

const NONE: TourState = { seen: new Set(), running: null }

describe('the tours state', () => {
  it('marks a tour seen when it starts, and keeps it seen when it ends', () => {
    const started = tourReducer(NONE, { type: 'start', tour: 'simulator' })
    expect(started).toEqual({ seen: new Set(['simulator']), running: 'simulator' })

    expect(tourReducer(started, { type: 'end' })).toEqual({
      seen: new Set(['simulator']),
      running: null,
    })
  })

  it('forgets only the tours asked for again, and stops the running one', () => {
    const state: TourState = {
      seen: new Set(['replay_picker', 'replay_watch', 'simulator']),
      running: 'simulator',
    }

    expect(
      tourReducer(state, { type: 'ask_again', tours: ['replay_picker', 'replay_watch'] }),
    ).toEqual({ seen: new Set(['simulator']), running: null })
  })

  it('reads back from storage what it saved, and removes what is no longer seen', () => {
    const storage = memoryStorage({ [storageKey('assistant')]: 'seen', other: 'kept' })

    saveSeen(storage, new Set(['simulator']))

    expect(loadSeen(storage)).toEqual(new Set(['simulator']))
    expect(storage.getItem(storageKey('assistant'))).toBeNull()
    expect(storage.getItem('other')).toBe('kept')
  })

  it('treats a stored value other than seen as not seen', () => {
    expect(loadSeen(memoryStorage({ [storageKey('simulator')]: 'yes' }))).toEqual(new Set())
  })
})
