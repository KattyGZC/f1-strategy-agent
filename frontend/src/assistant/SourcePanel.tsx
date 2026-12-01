import type { components } from '../api/schema.ts'
import { NOTHING } from '../format.ts'
import { COMPOUND_LOOK } from '../look.ts'
import { StrategyResults } from '../simulator/StrategyResults.tsx'
import type { Source } from './answer.ts'
import { ROW_TABLE_LABEL } from './labels.ts'

type Schemas = components['schemas']
type Row = Schemas['RowSourceBody']
type Simulation = Schemas['SimulationSourceBody']

interface Props {
  number: number
  source: Source
  onClose(): void
}

export function SourcePanel({ number, source, onClose }: Readonly<Props>) {
  return (
    <aside className="source panel" aria-label={`Source ${number}`}>
      <header className="panel-head">
        <span className="label">Source {number}</span>
        <button type="button" className="link" onClick={onClose}>
          Close
        </button>
      </header>
      {source.kind === 'row' ? <RowFacts row={source} /> : <SimulationFacts simulation={source} />}
    </aside>
  )
}

/** The cited row as the tool returned it, under the clean model's own column names: the data
 * the answer read, not a rewording of it. */
function RowFacts({ row }: Readonly<{ row: Row }>) {
  const columns = [...Object.entries(row.key), ...Object.entries(row.values)]
  return (
    <>
      <h3>{ROW_TABLE_LABEL[row.table]}</h3>
      <p className="muted">
        {row.year} {row.meeting_name}, session {row.session_key}
      </p>
      <dl className="facts source-row">
        {columns.map(([column, value]) => (
          <div key={column}>
            <dt className="mono">{column}</dt>
            <dd className="mono">{formatValue(value)}</dd>
          </div>
        ))}
      </dl>
    </>
  )
}

/** The strategies the answer asked the simulator for, and its answer as the Simulator tab
 * shows it. */
function SimulationFacts({ simulation }: Readonly<{ simulation: Simulation }>) {
  const car =
    simulation.driver_number === null ? 'the average car' : `car ${simulation.driver_number}`
  return (
    <>
      <h3>Simulation</h3>
      <p className="muted">
        {simulation.year} {simulation.meeting_name}, session {simulation.session_key}, for {car}
      </p>
      <ol className="asked-strategies" aria-label="Strategies asked for">
        {simulation.strategies.map((stints, index) => (
          <li key={index}>
            Strategy {index + 1}: {stints.map(describeStint).join(', then ')}
          </li>
        ))}
      </ol>
      <StrategyResults simulation={simulation} outdated={false} />
    </>
  )
}

function describeStint(stint: Schemas['StintRequest']): string {
  const tyre =
    stint.tyre_age_at_start_laps === 0 ? 'new' : `${stint.tyre_age_at_start_laps} laps old`
  return `${COMPOUND_LOOK[stint.compound].label} for ${stint.laps} laps (${tyre})`
}

function formatValue(value: string | number | boolean | null): string {
  if (value === null) {
    return NOTHING
  }
  if (typeof value === 'boolean') {
    return value ? 'yes' : 'no'
  }
  return String(value)
}
