import type { components } from '../api/schema.ts'
import type { Declined } from './answer.ts'

type Suggestion = components['schemas']['SuggestionResponse']

interface Props {
  declined: Declined | null
  suggestions: readonly Suggestion[]
  onAsk(question: string): void
}

export function DeclinedOffer({ declined, suggestions, onAsk }: Readonly<Props>) {
  const offered =
    declined === null
      ? undefined
      : suggestions.find((suggestion) => suggestion.suggestion_id === declined.suggestionId)
  return offered === undefined ? null : (
    <div className="declined-offer">
      <span className="label">Ask instead</span>
      <button type="button" className="chip suggestion" onClick={() => onAsk(offered.question)}>
        {offered.question}
      </button>
    </div>
  )
}
