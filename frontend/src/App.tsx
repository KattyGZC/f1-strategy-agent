import { useState, type ReactNode } from 'react'

import type { ApiClient } from './api/client.ts'
import { AssistantScreen } from './assistant/AssistantScreen.tsx'
import type { LoadExample } from './assistant/recording.ts'
import { HelpScreen } from './guide/HelpScreen.tsx'
import { TourProvider } from './guide/TourProvider.tsx'
import { HealthStatus } from './HealthStatus.tsx'
import { ReplayScreen } from './replay/ReplayScreen.tsx'
import type { OpenEventStream } from './replay/stream.ts'
import { panelId, SCREENS, tabId, useScreen, type Screen } from './screens.ts'
import { ScreenTabs } from './ScreenTabs.tsx'
import { SimulatorScreen, type RaceRequest } from './simulator/SimulatorScreen.tsx'

interface Props {
  apiClient: ApiClient
  openStream: OpenEventStream
  loadExample: LoadExample
  /** Where the browser remembers the tours it has seen. */
  storage: Storage
}

export default function App({ apiClient, openStream, loadExample, storage }: Readonly<Props>) {
  const [screen, openScreen] = useScreen()
  // Every panel exists, so each tab controls one; a screen mounts when first opened and stays,
  // so a replay keeps playing while the simulator is open.
  const [opened, setOpened] = useState<ReadonlySet<Screen>>(() => new Set([screen]))
  if (!opened.has(screen)) {
    setOpened(new Set([...opened, screen]))
  }
  const [raceRequest, setRaceRequest] = useState<RaceRequest | null>(null)

  const simulate = (sessionKey: number) => {
    setRaceRequest({ sessionKey })
    openScreen('simulator')
  }

  const content: Record<Screen, ReactNode> = {
    replay: (
      <ReplayScreen
        client={apiClient}
        openStream={openStream}
        onSimulate={simulate}
        onAsk={() => openScreen('assistant')}
      />
    ),
    simulator: <SimulatorScreen client={apiClient} request={raceRequest} />,
    assistant: <AssistantScreen client={apiClient} loadExample={loadExample} />,
    help: <HelpScreen onOpen={openScreen} />,
  }

  return (
    <TourProvider storage={storage}>
      <div className="app">
        <header className="app-header">
          <span className="brand-mark" aria-hidden="true" />
          <div>
            <h1>F1 Strategy Agent</h1>
            <span className="label">Pit wall for past Grands Prix</span>
          </div>
          <ScreenTabs screen={screen} onSelect={openScreen} />
          <HealthStatus client={apiClient} />
        </header>
        <main>
          {SCREENS.map((each) => (
            <section
              key={each}
              role="tabpanel"
              id={panelId(each)}
              aria-labelledby={tabId(each)}
              hidden={each !== screen}
            >
              {opened.has(each) ? content[each] : null}
            </section>
          ))}
        </main>
        <footer className="app-footer">
          Fan project. Not affiliated with Formula 1 or the FIA. Data from{' '}
          <a href="https://openf1.org">OpenF1</a>.
        </footer>
      </div>
    </TourProvider>
  )
}
