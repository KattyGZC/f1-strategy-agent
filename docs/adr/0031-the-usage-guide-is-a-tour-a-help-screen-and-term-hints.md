# 0031. The usage guide is a react-joyride tour per screen, a Help screen and term hints, from one text catalog

- Status: Accepted
- Date: 2026-12-29

## Context

Phase 7 made the app public with no login (ADR 0026). Its screens assume the visitor knows F1 strategy terms (stint, compound, pit loss, degradation) and the app's own controls (seek to a lap, the followed driver, up to 4 strategies), and nothing on the page explained them (issue #87). The author chose three forms together: a tour per screen that can be skipped and taken again, a page of help for the whole site, and inline definitions where a term needs one. A tour that has been seen is remembered in the browser.

ADR 0018 keeps the frontend free of dependencies a few lines of code can replace. A tour cannot: its card has to be placed next to an element anywhere on the page, flip at the screen's edges, follow scrolling and resizing, dim the rest of the page and hold the keyboard focus while it is open. Libraries compared on 2026-12-29 (npm registry and each project's README):

- **react-joyride 3.2.0.** MIT. Peer range React 16.8 to 19. Positions with Floating UI; 10 runtime dependencies. Its README claims "Focus trapping, keyboard navigation, and ARIA support". A custom tooltip component receives the dialog's props and the buttons' actions.
- **driver.js 1.14.0.** MIT, framework-agnostic: it works on DOM elements outside React. Its pages say nothing about ARIA.
- **Shepherd.js 16.0.0 / react-shepherd 8.0.0.** AGPL-3.0, or a paid commercial license. This repo is MIT and public.
- **Our own card.** No dependency, but a fixed card instead of one anchored to the element, and no spotlight; anchoring it well is what the libraries already do.

## Decision

The tour is react-joyride, in uncontrolled mode, mounted only while its tour runs, with our own tooltip component. Each screen's host (`guide/TourHost.tsx`) holds the "Take the tour" button and opens its tour on its own the first time it is shown in a browser. Which tours a browser has seen is a reducer (`guide/tourState.ts`) saved in `localStorage` through an injected `Storage`. The Help screen is a fourth tab (ADR 0018), and a term hint is a disclosure button next to the term. Every text of the guide lives in `guide/content.ts`.

## Consequences

- One new runtime dependency, react-joyride, with its own dependencies (Floating UI among them). It renders into its own portal at the end of `body`, outside its screen's panel, so a tour is drawn only while its screen is the one in the URL (`TOUR_SCREEN`): going back in the history hides it, and opening the screen again shows it from its first step.
- Joyride's beacon and loader inject a `<style>` element, which the content security policy blocks (ADR 0020, `default-src 'self'`): the beacon is skipped and the loader is off. Checked on 2026-12-29 by serving the production build with nginx's policy: no `<style>` was injected and every tour ran.
- A tour step points at an element marked `data-tour` with a member of `TOUR_TARGETS`; a test per tour checks that every step's element exists on its screen, so renaming or removing a marked element fails `make check`.
- The tooltip spreads Joyride's props, so it is an `alertdialog` with `aria-modal` and a focus trap while it is open. Escape skips the whole tour (`dismissKeyAction` is off, the tooltip handles the key), a click on the dimmed page does nothing, and closing returns the focus to the "Take the tour" button. Issue #88 audits it with the rest of the screens.
- A tour is seen as soon as it opens, so it opens on its own once per browser even if the visitor reloads in the middle; the Help screen asks for a screen's tours again by forgetting them, and each opens where its screen is shown.
- A term hint is never inside a `<label>`, whose first button would become the control the label names; a field with a hint uses a `<label htmlFor>` instead.
- A second language (#13) translates `guide/content.ts` with the rest of the interface. Joyride's own strings are not shown: the tooltip writes the guide's labels.
