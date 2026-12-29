import { useId, useState, type KeyboardEvent } from 'react'

import { GLOSSARY, GUIDE_TEXT, type Term } from './content.ts'

/** A term's definition next to where the term appears: a disclosure button that shows it. Kept
 * out of a `<label>`, whose first button would become the control it labels. */
export function TermHint({ term }: Readonly<{ term: Term }>) {
  const [open, setOpen] = useState(false)
  const definitionId = useId()
  const { name, definition } = GLOSSARY[term]

  const onKeyDown = (event: KeyboardEvent) => {
    if (open && event.key === 'Escape') {
      event.stopPropagation()
      setOpen(false)
    }
  }

  return (
    <span className="term-hint" onKeyDown={onKeyDown}>
      <button
        type="button"
        className="term-hint-toggle"
        aria-expanded={open}
        aria-controls={definitionId}
        aria-label={GUIDE_TEXT.hint(name.toLowerCase())}
        onClick={() => setOpen(!open)}
      >
        ?
      </button>
      <span id={definitionId} className="term-hint-text" hidden={!open}>
        <strong>{name}.</strong> {definition}
      </span>
    </span>
  )
}
