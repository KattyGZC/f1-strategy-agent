import {
  GLOSSARY,
  GUIDE_TEXT,
  GUIDED_SCREENS,
  HELP,
  TERMS,
  toursOf,
  type GuidedScreen,
} from './content.ts'
import { useTours } from './tourState.ts'

export function HelpScreen({ onOpen }: Readonly<{ onOpen(screen: GuidedScreen): void }>) {
  const tours = useTours()

  const takeTour = (screen: GuidedScreen) => {
    tours.askAgain(toursOf(screen))
    onOpen(screen)
  }

  return (
    <article className="help">
      <section className="help-intro">
        <h2 className="hero">{HELP.title}</h2>
        <p className="muted">{HELP.intro}</p>
      </section>
      <section aria-labelledby="help-screens">
        <h3 id="help-screens">{HELP.screensTitle}</h3>
        <div className="help-screens">
          {GUIDED_SCREENS.map((screen) => (
            <ScreenSection key={screen} screen={screen} onTour={() => takeTour(screen)} />
          ))}
        </div>
      </section>
      <Glossary />
      <section aria-labelledby="help-limits">
        <h3 id="help-limits">{HELP.limitsTitle}</h3>
        <ul className="help-limits">
          {HELP.limits.map((limit) => (
            <li key={limit}>{limit}</li>
          ))}
        </ul>
      </section>
    </article>
  )
}

function ScreenSection({ screen, onTour }: Readonly<{ screen: GuidedScreen; onTour(): void }>) {
  const guide = HELP.screens[screen]
  return (
    <section className="panel help-screen" aria-label={guide.title}>
      <h4>{guide.title}</h4>
      <p className="muted">{guide.purpose}</p>
      <ol>
        {guide.steps.map((step) => (
          <li key={step}>{step}</li>
        ))}
      </ol>
      <button type="button" className="chip" onClick={onTour}>
        {GUIDE_TEXT.take}: {guide.title}
      </button>
    </section>
  )
}

function Glossary() {
  return (
    <section aria-labelledby="help-terms">
      <h3 id="help-terms">{HELP.glossaryTitle}</h3>
      <dl className="panel glossary">
        {TERMS.map((term) => (
          <div key={term}>
            <dt>{GLOSSARY[term].name}</dt>
            <dd className="muted">{GLOSSARY[term].definition}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}
