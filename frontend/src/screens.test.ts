import { describe, expect, it } from 'vitest'

import { hashOf, screenAfter, screenForKey, screenOf } from './screens.ts'

describe('the screens', () => {
  it.each([
    ['#/replay', 'replay'],
    ['#/simulator', 'simulator'],
    ['#/assistant', 'assistant'],
    ['#/help', 'help'],
    ['', 'replay'],
    ['#/pit-wall', 'replay'],
    ['#simulator', 'replay'],
  ] as const)('open %j as the %s', (hash, screen) => {
    expect(screenOf(hash)).toBe(screen)
  })

  it('name themselves in the hash they are read from', () => {
    expect(screenOf(hashOf('simulator'))).toBe('simulator')
  })

  it.each([
    ['replay', 1, 'simulator'],
    ['simulator', 1, 'assistant'],
    ['assistant', 1, 'help'],
    ['help', 1, 'replay'],
    ['replay', -1, 'help'],
    ['simulator', -5, 'replay'],
  ] as const)('go from the %s %i tabs to the %s', (from, steps, to) => {
    expect(screenAfter(from, steps)).toBe(to)
  })

  it.each([
    ['replay', 'ArrowRight', 'simulator'],
    ['replay', 'ArrowLeft', 'help'],
    ['assistant', 'Home', 'replay'],
    ['replay', 'End', 'help'],
    ['replay', 'Enter', null],
    ['simulator', 'a', null],
  ] as const)('open from the %s on %s the %s', (from, key, to) => {
    expect(screenForKey(from, key)).toBe(to)
  })
})
