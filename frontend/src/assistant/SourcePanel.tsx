import { NOTHING } from '../format.ts'
import type { RowSource } from './answer.ts'
import { ROW_TABLE_LABEL } from './labels.ts'

interface Props {
  number: number
  source: RowSource
  onClose(): void
}

/** The cited row as the tool returned it, under the clean model's own column names: the data
 * the answer read, not a rewording of it. */
export function SourcePanel({ number, source, onClose }: Readonly<Props>) {
  const columns = [...Object.entries(source.key), ...Object.entries(source.values)]
  return (
    <aside className="source panel" aria-label={`Source ${number}`}>
      <header className="panel-head">
        <span className="label">Source {number}</span>
        <button type="button" className="link" onClick={onClose}>
          Close
        </button>
      </header>
      <h3>{ROW_TABLE_LABEL[source.table]}</h3>
      <p className="muted">
        {source.year} {source.meeting_name}, session {source.session_key}
      </p>
      <dl className="facts source-row">
        {columns.map(([column, value]) => (
          <div key={column}>
            <dt className="mono">{column}</dt>
            <dd className="mono">{formatValue(value)}</dd>
          </div>
        ))}
      </dl>
    </aside>
  )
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
