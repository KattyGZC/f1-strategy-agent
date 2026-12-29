import { SCREENS, type Screen } from '../screens.ts'

/** Every text of the usage guide, in one place so a second language translates one file (#13). */

export const TERMS = [
  'stint',
  'compound',
  'tyre_age',
  'degradation',
  'pit_stop',
  'pit_loss',
  'interval',
  'gap_to_leader',
  'track_flag',
  'race_control',
  'average_car',
  'model_error',
  'extrapolated',
  'citation',
] as const
export type Term = (typeof TERMS)[number]

interface Definition {
  readonly name: string
  readonly definition: string
}

export const GLOSSARY: Readonly<Record<Term, Definition>> = {
  stint: {
    name: 'Stint',
    definition:
      'The laps a driver runs on one set of tyres, from the start or a pit stop to the next stop or the finish.',
  },
  compound: {
    name: 'Compound',
    definition:
      'The type of tyre. Soft is the fastest and wears out first, Hard lasts longest, Medium sits between them; Intermediate and Wet are for a damp or wet track.',
  },
  tyre_age: {
    name: 'Tyre age',
    definition:
      'How many laps a set of tyres has already run. A stint can start on a used set, such as one run in qualifying.',
  },
  degradation: {
    name: 'Degradation',
    definition:
      'How much slower each lap gets as the tyre ages. The model measures it per compound on the race it was calibrated on.',
  },
  pit_stop: {
    name: 'Pit stop',
    definition:
      'A drive through the pit lane to change tyres. The lap that ends in the pit lane is the in-lap; the lap that leaves it is the out-lap.',
  },
  pit_loss: {
    name: 'Pit loss',
    definition:
      "The time a stop costs: the in-lap and the out-lap against the driver's laps either side of them, the median over the race's stops. Fewer than 5 measured stops make it not reliable.",
  },
  interval: {
    name: 'Interval',
    definition: 'The time to the car one place ahead, or the laps behind it when it is lapped.',
  },
  gap_to_leader: {
    name: 'Gap to leader',
    definition: 'The time to the car in first place, or the laps behind it when it is lapped.',
  },
  track_flag: {
    name: 'Track flag',
    definition:
      'The flag shown to the whole track: green for racing, yellow for danger, red when the session is stopped.',
  },
  race_control: {
    name: 'Race control',
    definition:
      'The messages the race director sends during a session: flags, the safety car, penalties and track limits.',
  },
  average_car: {
    name: 'The average car',
    definition:
      "The race's car with no driver's own pace added: the model's base for every driver of that race.",
  },
  model_error: {
    name: 'Model error',
    definition:
      "How far, on average, the model's lap times miss the real laps it was calibrated on (the root mean square of the difference).",
  },
  extrapolated: {
    name: 'Extrapolated',
    definition:
      'A lap on a tyre older or newer than any the race ran on that compound: the model goes beyond what it measured.',
  },
  citation: {
    name: 'Citation',
    definition:
      'A numbered link in an answer to the row, the article or the simulation a number came from.',
  },
}

/** The places a tour step points at; each is marked on one element of its screen. */
export const TOUR_TARGETS = [
  'replay_sessions',
  'replay_speed',
  'replay_start',
  'replay_tower',
  'replay_driver',
  'replay_side',
  'replay_playback',
  'replay_links',
  'simulator_race',
  'simulator_model',
  'simulator_driver',
  'simulator_strategies',
  'simulator_simulate',
  'assistant_suggestions',
  'assistant_question',
] as const
export type TourTarget = (typeof TOUR_TARGETS)[number]

export const TOURS = ['replay_picker', 'replay_watch', 'simulator', 'assistant'] as const
export type Tour = (typeof TOURS)[number]

export interface TourStep {
  /** `null` for a step about the whole screen. */
  readonly target: TourTarget | null
  readonly title: string
  readonly body: string
}

type Steps = readonly [TourStep, ...TourStep[]]

export const TOUR_STEPS: Readonly<Record<Tour, Steps>> = {
  replay_picker: [
    {
      target: null,
      title: 'Relive a race',
      body: 'This screen plays a past session back as if it were live: the timing, the weather and race control, in the order they happened.',
    },
    {
      target: 'replay_sessions',
      title: 'Pick a session',
      body: 'Each card is a Grand Prix. Choose one of its sessions.',
    },
    {
      target: 'replay_speed',
      title: 'Choose a speed',
      body: 'At 60x a two-hour race plays in about two minutes, and 1x is real time. You can change it while it plays.',
    },
    {
      target: 'replay_start',
      title: 'Start it',
      body: 'The session opens about an hour before the start, so the grid, the weather and race control come first. Once it plays, a short tour shows its controls.',
    },
  ],
  replay_watch: [
    {
      target: 'replay_tower',
      title: 'The timing',
      body: 'Every car in order: the interval to the car ahead or the gap to the leader, the last lap, the tyre and its age, and the last stop. Select a driver to follow them.',
    },
    {
      target: 'replay_driver',
      title: 'The followed driver',
      body: 'Their last lap, its three sectors and the speeds at the speed traps.',
    },
    {
      target: 'replay_side',
      title: 'Weather and race control',
      body: 'The latest weather reading and every message of race control: flags, the safety car, penalties.',
    },
    {
      target: 'replay_playback',
      title: 'Drive the replay',
      body: 'Pause, resume, change the speed, go to a lap, or stop and choose another session.',
    },
    {
      target: 'replay_links',
      title: 'Go further',
      body: "Compare this race's strategies in the Simulator, or ask the Assistant about it.",
    },
  ],
  simulator: [
    {
      target: 'simulator_race',
      title: 'Pick a race',
      body: 'Only races with a calibrated model are listed: each is simulated on what was measured in that race alone.',
    },
    {
      target: 'simulator_model',
      title: 'What the model measured',
      body: "The race's pit loss, the compounds it calibrated with the tyre ages it saw, and how far its lap times miss the real ones.",
    },
    {
      target: 'simulator_driver',
      title: 'A driver or the average car',
      body: "A driver adds their own pace in that race to the model's; the average car leaves it out.",
    },
    {
      target: 'simulator_strategies',
      title: 'Build up to four strategies',
      body: "Each strategy is its stints in order: a compound, its laps and the tyre's age at the start. The laps must add up to the race's.",
    },
    {
      target: 'simulator_simulate',
      title: 'Simulate and compare',
      body: "Each strategy gets its total time, its gap to the fastest, its stops and a lap-time chart. Read what the simulation leaves out under the results: it counts the same for every strategy, so compare them with each other, not with the race's result.",
    },
  ],
  assistant: [
    {
      target: null,
      title: 'Ask about a past race',
      body: 'The assistant looks every fact up in the race data or the regulations before it answers. It never writes a number a tool did not return.',
    },
    {
      target: 'assistant_suggestions',
      title: 'Start with an example',
      body: 'Each suggestion is a question it answers well. Selecting one asks it at once.',
    },
    {
      target: 'assistant_question',
      title: 'Or ask your own',
      body: 'It can read results and the grid, stints and stops, lap times, race control and the weather, search the FIA Sporting Regulations, and simulate strategies. Live data and races not run yet are out of reach.',
    },
    {
      target: null,
      title: 'Check where each number comes from',
      body: 'Every number in the answer carries a citation: select it to see the row, the article or the simulation it came from.',
    },
  ],
}

export type GuidedScreen = Exclude<Screen, 'help'>

export const GUIDED_SCREENS: readonly GuidedScreen[] = SCREENS.filter(
  (screen): screen is GuidedScreen => screen !== 'help',
)

export const TOUR_SCREEN: Readonly<Record<Tour, GuidedScreen>> = {
  replay_picker: 'replay',
  replay_watch: 'replay',
  simulator: 'simulator',
  assistant: 'assistant',
}

export function toursOf(screen: GuidedScreen): readonly Tour[] {
  return TOURS.filter((tour) => TOUR_SCREEN[tour] === screen)
}

export const GUIDE_TEXT = {
  take: 'Take the tour',
  step: (number: number, count: number) => `Tour, step ${number} of ${count}`,
  back: 'Back',
  next: 'Next',
  done: 'Done',
  skip: 'Skip the tour',
  hint: (term: string) => `What ${term} means`,
} as const

interface ScreenGuide {
  readonly title: string
  readonly purpose: string
  readonly steps: readonly string[]
}

export const HELP = {
  title: 'How to use this site',
  intro:
    'F1 Strategy Agent replays past Formula 1 sessions as if they were live, simulates race strategies on a model calibrated on each race, and answers questions with facts it looked up. The data comes from OpenF1 and covers the seasons loaded on this server; nothing here is live.',
  screensTitle: 'The screens',
  glossaryTitle: 'Terms',
  limitsTitle: 'What it does not do',
  limits: [
    'It shows no live session: every session was run and settled before it was loaded.',
    "The Simulator predicts a strategy only in the race its model was calibrated on, and leaves out what that race's data cannot measure, listed under each result.",
    'The Assistant has a daily and a monthly budget. When it runs out, the tab shows a recorded answer until the budget resets.',
  ],
  screens: {
    replay: {
      title: 'Replay',
      purpose: 'Watch a past session unfold, at real time or faster.',
      steps: [
        'Pick a Grand Prix and one of its sessions.',
        'Choose a playback speed and start the replay.',
        'Select a driver in the timing to follow them.',
        'Pause, change the speed, go to a lap, or choose another session.',
      ],
    },
    simulator: {
      title: 'Simulator',
      purpose:
        "Compare up to four pit strategies for a race, on the lap-time model calibrated on that race's own laps.",
      steps: [
        'Pick a calibrated race.',
        'Choose a driver, or the average car.',
        "Give each strategy its stints: a compound, its laps and the tyre's age at the start.",
        'Simulate, then compare the totals, the gaps and the chart.',
      ],
    },
    assistant: {
      title: 'Assistant',
      purpose:
        'Ask about a past race or the regulations, and get an answer whose every number is cited.',
      steps: [
        'Select a suggested question, or type your own.',
        'Follow the steps while it looks the facts up.',
        'Select a citation to see the row, the article or the simulation behind a number.',
      ],
    },
  } satisfies Readonly<Record<GuidedScreen, ScreenGuide>>,
} as const
