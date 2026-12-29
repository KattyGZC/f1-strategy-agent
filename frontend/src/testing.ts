import type { components } from './api/schema.ts'
import type { Recording } from './assistant/recording.ts'
import type { EventStream, OpenEventStream } from './replay/stream.ts'

type Schemas = components['schemas']

export const API_ORIGIN = 'http://api.test'

export function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

export type Route = (request: Request) => Response | Promise<Response>

/** A route that answers only by rejecting, as fetch does, once its request is aborted. */
export const abortable: Route = (request) =>
  new Promise((_, reject) =>
    request.signal.addEventListener('abort', () => reject(new DOMException('', 'AbortError'))),
  )

export function fakeApi(routes: Readonly<Record<string, Route>>) {
  const requests: Request[] = []
  const fetchImpl: typeof fetch = (input) => {
    if (!(input instanceof Request)) {
      throw new TypeError('openapi-fetch is expected to pass a Request')
    }
    requests.push(input)
    const route = routes[`${input.method} ${new URL(input.url).pathname}`]
    return route === undefined
      ? Promise.reject(new TypeError(`no route for ${input.method} ${input.url}`))
      : Promise.resolve(route(input))
  }
  return { fetchImpl, requests }
}

export const CONNECTING = 0
export const CLOSED = 2

/** An EventSource the test drives: it delivers what the test emits, nothing else. */
export class FakeEventStream implements EventStream {
  readyState = CONNECTING
  readonly path: string
  private readonly listeners = new Map<string, ((event: Event) => void)[]>()

  constructor(path: string) {
    this.path = path
  }

  addEventListener(type: string, listener: (event: Event) => void): void {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), listener])
  }

  close(): void {
    this.readyState = CLOSED
  }

  emit(type: string, data: unknown): void {
    this.dispatch(new MessageEvent(type, { data: JSON.stringify(data) }))
  }

  dispatch(event: Event): void {
    for (const listener of this.listeners.get(event.type) ?? []) {
      listener(event)
    }
  }

  fail(readyState: number): void {
    this.readyState = readyState
    this.dispatch(new Event('error'))
  }
}

export function fakeStreams() {
  const streams: FakeEventStream[] = []
  const open: OpenEventStream = (path) => {
    const stream = new FakeEventStream(path)
    streams.push(stream)
    return stream
  }
  return { open, streams }
}

export const EVENT_AT = '2024-03-02T15:03:27.000Z'

export const SESSION: Schemas['SessionResponse'] = {
  session_key: 9472,
  meeting_key: 1229,
  session_type: 'Race',
  session_name: 'Race',
  date_start: '2024-03-02T15:00:00Z',
  year: 2024,
  meeting_name: 'Bahrain Grand Prix',
  circuit_short_name: 'Sakhir',
  country_name: 'Bahrain',
}

export const VERSTAPPEN: Schemas['DriverResponse'] = {
  driver_number: 1,
  name_acronym: 'VER',
  full_name: 'Max VERSTAPPEN',
  team_name: 'Red Bull Racing',
  team_colour: '3671C6',
}

export const LECLERC: Schemas['DriverResponse'] = {
  driver_number: 16,
  name_acronym: 'LEC',
  full_name: 'Charles LECLERC',
  team_name: 'Ferrari',
  team_colour: 'E8002D',
}

export const ENTRY: Schemas['SessionEntryResponse'] = {
  ...SESSION,
  drivers: [VERSTAPPEN, LECLERC],
  last_lap_number: 57,
}

export function replayReset(lapNumber: number, sessionS: number): Schemas['ReplayResetEvent'] {
  return { kind: 'replay_reset', lap_number: lapNumber, session_s: sessionS }
}

export const REPLAY: Schemas['ReplayResponse'] = {
  replay_id: 'replay-1',
  session_key: SESSION.session_key,
  status: 'playing',
  speed: 1,
  session_s: 0,
  failure: null,
}

export function position(driverNumber: number, at_position: number): Schemas['PositionEvent'] {
  return { kind: 'position', at: EVENT_AT, driver_number: driverNumber, position: at_position }
}

export function interval(
  driverNumber: number,
  gaps: Partial<Omit<Schemas['IntervalEvent'], 'kind' | 'at' | 'driver_number'>>,
): Schemas['IntervalEvent'] {
  return {
    kind: 'interval',
    at: EVENT_AT,
    driver_number: driverNumber,
    gap_to_leader_s: null,
    gap_to_leader_laps: null,
    interval_s: null,
    interval_laps: null,
    ...gaps,
  }
}

export function lap(
  driverNumber: number,
  lapNumber: number,
  fields: Partial<Schemas['LapEvent']> = {},
): Schemas['LapEvent'] {
  return {
    kind: 'lap',
    at: EVENT_AT,
    driver_number: driverNumber,
    lap_number: lapNumber,
    lap_duration: 92.608,
    duration_sector_1: 29.1,
    duration_sector_2: 39.5,
    duration_sector_3: 24.008,
    i1_speed: 290,
    i2_speed: 250,
    st_speed: 310,
    is_pit_out_lap: false,
    compound: 'SOFT',
    tyre_age_laps: 3,
    ...fields,
  }
}

export function pit(driverNumber: number, lapNumber: number): Schemas['PitEvent'] {
  return {
    kind: 'pit',
    at: EVENT_AT,
    driver_number: driverNumber,
    lap_number: lapNumber,
    lane_duration: 22.4,
    stop_duration: 2.4,
  }
}

export function raceControl(
  seq: number,
  message: string,
  fields: Partial<Schemas['RaceControlEvent']> = {},
): Schemas['RaceControlEvent'] {
  return {
    kind: 'race_control',
    at: EVENT_AT,
    seq,
    category: 'Flag',
    flag: 'GREEN',
    scope: 'Track',
    sector: null,
    driver_number: null,
    lap_number: null,
    qualifying_phase: null,
    message,
    ...fields,
  }
}

export const WEATHER: Schemas['WeatherEvent'] = {
  kind: 'weather',
  at: EVENT_AT,
  air_temperature: 18.4,
  track_temperature: 26.1,
  humidity: 46,
  pressure: 1017.2,
  rainfall: false,
  wind_speed: 1.2,
  wind_direction: 135,
}

export const OVERTAKE: Schemas['OvertakeEvent'] = {
  kind: 'overtake',
  at: EVENT_AT,
  overtaking_driver_number: 16,
  overtaken_driver_number: 1,
  position: 1,
}

export const TEAM_RADIO: Schemas['TeamRadioEvent'] = {
  kind: 'team_radio',
  at: EVENT_AT,
  driver_number: 1,
  recording_url: 'https://livetiming.formula1.com/radio.mp3',
}

export const RACE: Schemas['RaceResponse'] = {
  session_key: SESSION.session_key,
  date_start: SESSION.date_start,
  year: 2024,
  meeting_name: 'Bahrain Grand Prix',
  circuit_short_name: 'Sakhir',
  country_name: 'Bahrain',
  race_laps: 57,
  pit_loss_measured: true,
}

export const RACE_MODEL: Schemas['RaceModelResponse'] = {
  session_key: SESSION.session_key,
  race_laps: 57,
  compounds: [
    { compound: 'SOFT', min_tyre_age_laps: 1, max_tyre_age_laps: 20, residual_rmse_s: 0.482883 },
    { compound: 'HARD', min_tyre_age_laps: 1, max_tyre_age_laps: 29, residual_rmse_s: 0.441294 },
  ],
  driver_numbers: [1, 16],
  residual_rmse_s: 0.453584,
  pit_loss: { pit_loss_s: 24.343, stops: 42, reliable: true },
  track_temperature: { min_c: 21.9, median_c: 22.8, max_c: 23.8 },
  rain_readings: 0,
  not_modelled: [
    'standing_start',
    'starting_fuel',
    'wind',
    'driver_aggressiveness',
    'track_temperature',
  ],
}

/** Age 0 is never calibrated (ADR 0017), so each stint's first lap is extrapolated. */
function simulatedLap(lapNumber: number, tyreAge: number, lapTimeS: number) {
  return {
    lap_number: lapNumber,
    tyre_age_laps: tyreAge,
    lap_time_s: lapTimeS,
    extrapolated: tyreAge === 0,
  }
}

/** A one-stop and a two-stop strategy on four laps that stand in for a race: synthetic laps, with
 * the totals and gaps the API answered for Bahrain 2024. */
export const ONE_STOP: Schemas['SimulatedResponse'] = {
  outcome: 'simulated',
  stints: [
    { compound: 'SOFT', laps: [simulatedLap(1, 0, 97.8), simulatedLap(2, 1, 97.9)] },
    { compound: 'HARD', laps: [simulatedLap(3, 0, 98.6), simulatedLap(4, 1, 98.5)] },
  ],
  stops: [{ in_lap: 2, pit_loss_s: 24.343 }],
  total_s: 5588.697,
  gap_to_fastest_s: 17.135,
  caveats: ['extrapolated_tyre_age'],
}

export const TWO_STOPS: Schemas['SimulatedResponse'] = {
  outcome: 'simulated',
  stints: [
    { compound: 'SOFT', laps: [simulatedLap(1, 0, 97.8)] },
    { compound: 'HARD', laps: [simulatedLap(2, 0, 98.7)] },
    { compound: 'HARD', laps: [simulatedLap(3, 0, 98.6), simulatedLap(4, 1, 98.4)] },
  ],
  stops: [
    { in_lap: 1, pit_loss_s: 24.343 },
    { in_lap: 2, pit_loss_s: 24.343 },
  ],
  total_s: 5571.562,
  gap_to_fastest_s: 0,
  caveats: ['extrapolated_tyre_age'],
}

export const REJECTED: Schemas['RejectedResponse'] = {
  outcome: 'rejected',
  reason: 'compound_not_calibrated',
  stint_number: 1,
}

export const SIMULATION: Schemas['SimulationResponse'] = {
  results: [
    ONE_STOP,
    TWO_STOPS,
    REJECTED,
    { outcome: 'rejected', reason: 'laps_do_not_add_up', stint_number: null },
  ],
  not_modelled: RACE_MODEL.not_modelled,
}

type AnswerEvent = Schemas['AnswerEventBody']

export const SUGGESTION: Schemas['SuggestionResponse'] = {
  suggestion_id: 'silverstone_winner',
  question: 'Who won the 2024 British Grand Prix, and where did they start?',
}

export const ASSISTANT: Schemas['AssistantResponse'] = {
  state: 'available',
  resumes_at: null,
  question_max_chars: 500,
  suggestions: [
    SUGGESTION,
    {
      suggestion_id: 'norris_monza_stops',
      question: 'How many stops did Norris make at Monza 2024, and on which compounds?',
    },
  ],
}

export const RESULT_ROW: Schemas['RowSourceBody'] = {
  kind: 'row',
  table: 'session_result',
  session_key: 9558,
  meeting_name: 'British Grand Prix',
  year: 2024,
  key: { driver_number: 44 },
  values: {
    full_name: 'Lewis HAMILTON',
    team_name: 'Mercedes',
    position: 1,
    gap_to_leader_s: null,
    dnf: false,
  },
}

/** A small hand-made recording: a step, its prose and citation, at the times they arrived. */
export const RECORDING: Recording = {
  question: SUGGESTION.question,
  events: [
    { at_ms: 0, event: { kind: 'step', step: 1, tool: 'race_results', status: 'running' } },
    { at_ms: 800, event: { kind: 'step', step: 1, tool: 'race_results', status: 'done' } },
    { at_ms: 1500, event: { kind: 'text', delta: 'Hamilton won' } },
    { at_ms: 1500, event: { kind: 'citation', number: 1, source: RESULT_ROW } },
    { at_ms: 2000, event: { kind: 'done', outcome: 'answered' } },
  ],
}

/** An event as the API writes it on the stream (ADR 0023). */
export function sseMessage(event: AnswerEvent): string {
  return `event: ${event.kind}\ndata: ${JSON.stringify(event)}\n\n`
}

/** An answer's stream the test writes while the screen reads it. */
export function answerStream() {
  const encoder = new TextEncoder()
  let writer: ReadableStreamDefaultController<Uint8Array> | null = null
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      writer = controller
    },
  })
  const write = (text: string) => writer?.enqueue(encoder.encode(text))
  return {
    route: (() =>
      new Response(body, { headers: { 'Content-Type': 'text/event-stream' } })) satisfies Route,
    write,
    send: (...events: AnswerEvent[]) => write(events.map(sseMessage).join('')),
    end: () => writer?.close(),
  }
}

/** A Web Storage held in memory, so each test starts from its own. */
export function memoryStorage(entries: Readonly<Record<string, string>> = {}): Storage {
  const items = new Map(Object.entries(entries))
  return {
    get length() {
      return items.size
    },
    key: (index) => [...items.keys()][index] ?? null,
    getItem: (key) => items.get(key) ?? null,
    setItem: (key, value) => {
      items.set(key, value)
    },
    removeItem: (key) => {
      items.delete(key)
    },
    clear: () => items.clear(),
  }
}
