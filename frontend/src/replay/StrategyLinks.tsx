import { useEffect, useState } from 'react'

import type { ApiClient } from '../api/client.ts'
import { tourTarget } from '../guide/tourTarget.ts'

/** Whether the replayed session is among the races the Simulator can run. */
type Calibration = 'checking' | 'calibrated' | 'not-calibrated' | 'unknown'

interface Props {
  client: ApiClient
  sessionKey: number
  onSimulate(sessionKey: number): void
  onAsk(): void
}

export function StrategyLinks({ client, sessionKey, onSimulate, onAsk }: Readonly<Props>) {
  const calibration = useCalibration(client, sessionKey)

  return (
    <section className="panel strategy" aria-label="Strategy" {...tourTarget('replay_links')}>
      <span className="label">Strategy</span>
      <p className="muted">
        Compare pit strategies on a calibrated race in the Simulator, or ask the Assistant about any
        race.
      </p>
      <div className="chips">
        {calibration === 'calibrated' ? (
          <button type="button" className="chip" onClick={() => onSimulate(sessionKey)}>
            Simulate this race
          </button>
        ) : null}
        <button type="button" className="chip" onClick={onAsk}>
          Ask the assistant
        </button>
      </div>
      {calibration === 'not-calibrated' ? (
        <p className="muted">This session has no calibrated model, so it cannot be simulated.</p>
      ) : null}
      {calibration === 'unknown' ? (
        <p className="muted">Could not check whether this race can be simulated.</p>
      ) : null}
    </section>
  )
}

function useCalibration(client: ApiClient, sessionKey: number): Calibration {
  const [calibration, setCalibration] = useState<Calibration>('checking')

  useEffect(() => {
    const controller = new AbortController()
    client
      .GET('/api/races', { signal: controller.signal })
      .then(({ data }) => {
        if (data === undefined) {
          setCalibration('unknown')
          return
        }
        const calibrated = data.some((race) => race.session_key === sessionKey)
        setCalibration(calibrated ? 'calibrated' : 'not-calibrated')
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setCalibration('unknown')
        }
      })
    return () => controller.abort()
  }, [client, sessionKey])

  return calibration
}
