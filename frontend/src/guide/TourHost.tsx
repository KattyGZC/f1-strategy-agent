import { useEffect, useId, useRef, type KeyboardEvent } from 'react'
import {
  EVENTS,
  Joyride,
  type EventData,
  type Placement,
  type Step,
  type TooltipRenderProps,
} from 'react-joyride'

import { useScreen } from '../screens.ts'
import { GUIDE_TEXT, TOUR_SCREEN, TOUR_STEPS, type Tour, type TourTarget } from './content.ts'
import { tourSelector } from './tourTarget.ts'
import { useTours } from './tourState.ts'

/** A step about the whole screen sits in the middle of the page, anchored to nothing. */
const WHOLE_PAGE = 'body'

// The beacon and the loader each inject a <style> element, which the content security policy
// blocks (ADR 0020): the tour opens on its step without a beacon, and shows no loader.
const OPTIONS = {
  skipBeacon: true,
  // The tooltip handles Escape itself, so it skips the whole tour rather than one step.
  dismissKeyAction: false,
  overlayClickAction: false,
  arrowColor: 'var(--panel)',
  overlayColor: 'rgb(5 6 10 / 70%)',
  spotlightRadius: 10,
  zIndex: 30,
} as const

/** Targets taller than the screen: the card goes beside them, where it stays in view. */
const DEFAULT_PLACEMENT: Placement = 'bottom'

const PLACEMENT: Readonly<Partial<Record<TourTarget, Placement>>> = {
  replay_tower: 'right-start',
}

function joyrideSteps(tour: Tour): Step[] {
  return TOUR_STEPS[tour].map(({ target, title, body }) =>
    target === null
      ? { target: WHOLE_PAGE, placement: 'center', title, content: body }
      : {
          target: tourSelector(target),
          placement: PLACEMENT[target] ?? DEFAULT_PLACEMENT,
          title,
          content: body,
        },
  )
}

/** Where a tour lives on its screen: the button that takes it, and the tour while it runs. The
 * tour opens on its own the first time its host is shown in this browser. */
export function TourHost({ tour }: Readonly<{ tour: Tour }>) {
  const { running, isSeen, start, end } = useTours()
  const unseen = !isSeen(tour)
  const takeButton = useRef<HTMLButtonElement>(null)
  // The tour draws over the whole page, outside its screen's panel: it shows only while its
  // screen is the one open, so going back in the history does not leave it over another screen.
  const [screen] = useScreen()
  const shown = running === tour && screen === TOUR_SCREEN[tour]

  useEffect(() => {
    if (unseen) {
      start(tour)
    }
  }, [unseen, tour, start])

  const onEvent = (data: EventData) => {
    if (data.type === EVENTS.TOUR_END) {
      end()
      takeButton.current?.focus()
    }
  }

  return (
    <>
      <button ref={takeButton} type="button" className="link tour-take" onClick={() => start(tour)}>
        {GUIDE_TEXT.take}
      </button>
      {shown ? (
        <Joyride
          run
          continuous
          steps={joyrideSteps(tour)}
          options={OPTIONS}
          tooltipComponent={TourTooltip}
          loaderComponent={null}
          onEvent={onEvent}
        />
      ) : null}
    </>
  )
}

/** The step's card. Joyride gives the dialog role and the buttons' actions; the labels are the
 * guide's own, so the card reads in the guide's language. */
function TourTooltip({
  step,
  index,
  size,
  isLastStep,
  backProps,
  primaryProps,
  skipProps,
  tooltipProps,
  controls,
}: Readonly<TooltipRenderProps>) {
  const titleId = useId()

  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === 'Escape') {
      event.preventDefault()
      controls.skip('button_skip')
    }
  }

  return (
    <div
      {...tooltipProps}
      className="panel tour-card"
      aria-labelledby={titleId}
      onKeyDown={onKeyDown}
    >
      <span className="label">{GUIDE_TEXT.step(index + 1, size)}</span>
      <h2 id={titleId}>{step.title}</h2>
      <p>{step.content}</p>
      <div className="tour-actions">
        <TourButton action={skipProps} label={GUIDE_TEXT.skip} className="link" />
        {index === 0 ? null : (
          <TourButton action={backProps} label={GUIDE_TEXT.back} className="chip" />
        )}
        <TourButton
          action={primaryProps}
          label={isLastStep ? GUIDE_TEXT.done : GUIDE_TEXT.next}
          className="chip chip--accent"
        />
      </div>
    </div>
  )
}

interface TourButtonProps {
  action: TooltipRenderProps['primaryProps']
  label: string
  className: string
}

function TourButton({ action, label, className }: Readonly<TourButtonProps>) {
  return (
    <button type="button" className={className} {...action} aria-label={label} title={label}>
      {label}
    </button>
  )
}
