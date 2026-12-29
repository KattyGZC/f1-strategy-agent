import { useId, type Dispatch } from 'react'

import { TermHint } from '../guide/TermHint.tsx'
import { tourTarget } from '../guide/tourTarget.ts'
import { COMPOUND_LOOK } from '../look.ts'
import { MAX_STINTS, MAX_STRATEGIES, MAX_TYRE_AGE_LAPS } from './bounds.ts'
import {
  lapsTyped,
  type Bench,
  type BenchAction,
  type Compound,
  type StintDraft,
  type StintField,
  type StrategyDraft,
} from './strategies.ts'

interface Props {
  bench: Bench
  compounds: Compound[]
  dispatch: Dispatch<BenchAction>
}

/** Each strategy's stints in order: the first starts on lap 1, the next on the lap after. */
export function StrategyForm({ bench, compounds, dispatch }: Readonly<Props>) {
  return (
    <div className="strategy-form" {...tourTarget('simulator_strategies')}>
      {bench.strategies.map((strategy, index) => (
        <StrategyFields
          key={strategy.id}
          number={index + 1}
          strategy={strategy}
          raceLaps={bench.raceLaps}
          compounds={compounds}
          removable={bench.strategies.length > 1}
          dispatch={dispatch}
        />
      ))}
      <button
        type="button"
        className="chip"
        disabled={bench.strategies.length >= MAX_STRATEGIES}
        onClick={() => dispatch({ type: 'add_strategy' })}
      >
        Add a strategy
      </button>
    </div>
  )
}

interface StrategyProps {
  number: number
  strategy: StrategyDraft
  raceLaps: number
  compounds: Compound[]
  removable: boolean
  dispatch: Dispatch<BenchAction>
}

function StrategyFields({
  number,
  strategy,
  raceLaps,
  compounds,
  removable,
  dispatch,
}: Readonly<StrategyProps>) {
  const strategyId = strategy.id
  return (
    <fieldset className={`panel strategy-fields series--${number}`}>
      <legend>Strategy {number}</legend>
      <div className="panel-head">
        <span className="mono small">
          {lapsTyped(strategy)} / {raceLaps} laps
        </span>
        {removable ? (
          <button
            type="button"
            className="link"
            onClick={() => dispatch({ type: 'remove_strategy', strategyId })}
          >
            Remove strategy {number}
          </button>
        ) : null}
      </div>
      {strategy.stints.map((stint, index) => (
        <StintFields
          key={stint.id}
          number={index + 1}
          stint={stint}
          compounds={compounds}
          removable={strategy.stints.length > 1}
          onEdit={(field) => dispatch({ type: 'edit_stint', strategyId, stintId: stint.id, field })}
          onRemove={() => dispatch({ type: 'remove_stint', strategyId, stintId: stint.id })}
        />
      ))}
      <button
        type="button"
        className="chip"
        disabled={strategy.stints.length >= MAX_STINTS}
        onClick={() => dispatch({ type: 'add_stint', strategyId })}
      >
        Add a stint
      </button>
    </fieldset>
  )
}

interface StintProps {
  number: number
  stint: StintDraft
  compounds: Compound[]
  removable: boolean
  onEdit(field: StintField): void
  onRemove(): void
}

function StintFields({
  number,
  stint,
  compounds,
  removable,
  onEdit,
  onRemove,
}: Readonly<StintProps>) {
  const compoundId = useId()
  const tyreAgeId = useId()
  return (
    <fieldset className="stint-fields">
      <legend className="label">Stint {number}</legend>
      <span className={`tyre tyre--${COMPOUND_LOOK[stint.compound].tone}`} aria-hidden="true" />
      <div className="field">
        <span className="field-head">
          <label className="label" htmlFor={compoundId}>
            Compound
          </label>
          <TermHint term="compound" />
        </span>
        <select
          id={compoundId}
          value={stint.compound}
          onChange={(event) => {
            const compound = compounds.find((calibrated) => calibrated === event.target.value)
            if (compound !== undefined) {
              onEdit({ compound })
            }
          }}
        >
          {compounds.map((compound) => (
            <option key={compound} value={compound}>
              {COMPOUND_LOOK[compound].label}
            </option>
          ))}
        </select>
      </div>
      <label className="field">
        <span className="label">Laps</span>
        <input
          type="number"
          inputMode="numeric"
          min={1}
          step={1}
          value={stint.laps}
          onChange={(event) => onEdit({ laps: event.target.value })}
        />
      </label>
      <div className="field">
        <span className="field-head">
          <label className="label" htmlFor={tyreAgeId}>
            Tyre age at start
          </label>
          <TermHint term="tyre_age" />
        </span>
        <input
          id={tyreAgeId}
          type="number"
          inputMode="numeric"
          min={0}
          max={MAX_TYRE_AGE_LAPS}
          step={1}
          value={stint.tyreAge}
          onChange={(event) => onEdit({ tyreAge: event.target.value })}
        />
      </div>
      {removable ? (
        <button type="button" className="link" onClick={onRemove}>
          Remove stint {number}
        </button>
      ) : null}
    </fieldset>
  )
}
