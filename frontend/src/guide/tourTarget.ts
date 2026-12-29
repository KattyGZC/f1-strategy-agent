import type { TourTarget } from './content.ts'

const TARGET_ATTRIBUTE = 'data-tour'

export function tourTarget(
  target: TourTarget,
): Readonly<Record<typeof TARGET_ATTRIBUTE, TourTarget>> {
  return { [TARGET_ATTRIBUTE]: target }
}

export function tourSelector(target: TourTarget): string {
  return `[${TARGET_ATTRIBUTE}="${target}"]`
}
