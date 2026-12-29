import { useId, useState, type FormEvent } from 'react'

import type { components } from '../api/schema.ts'
import { tourTarget } from '../guide/tourTarget.ts'

type Suggestion = components['schemas']['SuggestionResponse']

interface Props {
  maxChars: number
  suggestions: readonly Suggestion[]
  busy: boolean
  onAsk(question: string): void
}

/** One question at a time: typed, or a suggestion tapped, which asks it at once. */
export function AskForm({ maxChars, suggestions, busy, onAsk }: Readonly<Props>) {
  const [question, setQuestion] = useState('')
  const counterId = useId()
  const trimmed = question.trim()

  const submit = (event: FormEvent) => {
    event.preventDefault()
    onAsk(trimmed)
  }

  const askSuggestion = (suggested: string) => {
    setQuestion(suggested)
    onAsk(suggested)
  }

  return (
    <form className="ask-form panel" onSubmit={submit}>
      <div
        className="chips"
        role="group"
        aria-label="Suggested questions"
        {...tourTarget('assistant_suggestions')}
      >
        {suggestions.map((suggestion) => (
          <button
            key={suggestion.suggestion_id}
            type="button"
            className="chip suggestion"
            disabled={busy}
            onClick={() => askSuggestion(suggestion.question)}
          >
            {suggestion.question}
          </button>
        ))}
      </div>
      <label className="field" {...tourTarget('assistant_question')}>
        <span className="label">Your question</span>
        <textarea
          value={question}
          maxLength={maxChars}
          rows={3}
          aria-describedby={counterId}
          onChange={(event) => setQuestion(event.target.value)}
        />
      </label>
      <div className="ask-form-foot">
        <span id={counterId} className="small muted mono">
          {question.length} / {maxChars}
        </span>
        <button type="submit" className="primary" disabled={busy || trimmed === ''}>
          Ask
        </button>
      </div>
      <p className="small muted">
        Your question is sent to the model providers to be answered, and is stored nowhere.
      </p>
    </form>
  )
}
