import type { components } from '../api/schema.ts'

type Schemas = components['schemas']

export const TOOL_STEP_LABEL: Readonly<Record<Schemas['ToolName'], string>> = {
  find_races: 'Finding the race',
  race_results: 'Reading the classification and the grid',
  driver_strategy: "Reading the driver's stints and stops",
  lap_times: 'Reading lap times',
  race_control: 'Reading race control messages',
  weather: 'Reading the weather',
  search_rules: 'Searching the regulations',
  simulate_strategies: 'Simulating strategies',
  decline_question: 'Checking the question is in scope',
}

export const STEP_STATUS_LABEL: Readonly<Record<Schemas['StepStatus'], string>> = {
  running: 'Running',
  done: 'Done',
  empty: 'Found nothing',
  rejected: 'Asked for something invalid',
  failed: 'Failed',
}

export const ROW_TABLE_LABEL: Readonly<Record<Schemas['RowTable'], string>> = {
  session: 'Race',
  session_result: 'Classification',
  starting_grid: 'Starting grid',
  stint: 'Stint',
  pit: 'Pit stop',
  lap: 'Lap',
  race_control: 'Race control message',
  weather: 'Weather reading',
}

export const RULES_DOCUMENT_LABEL: Readonly<Record<Schemas['RulesDocument'], string>> = {
  sporting: 'Sporting Regulations',
  sporting_section_b: 'Regulations, Section B [Sporting]',
}

export const DECLINE_LABEL: Readonly<Record<Schemas['DeclineReason'], string>> = {
  future_race: 'That race has not been run yet, so there is no data about it.',
  live_data: 'Only past races are loaded, not live data.',
  season_not_loaded: 'That season is not loaded.',
  not_formula_1: 'This assistant only answers about Formula 1.',
  other: 'That is outside what this assistant can answer from its data.',
}

export const ASSISTANT_STATE_NOTICE: Readonly<Record<Schemas['AssistantState'], string>> = {
  available: 'The assistant cannot take a question right now.',
  paused: 'The assistant is paused until its budget resets.',
  disabled: 'The assistant is turned off on this server.',
}
