import type { Piece, RowSource } from './answer.ts'
import { blocksOf, type Inline } from './prose.ts'

interface Props {
  pieces: readonly Piece[]
  sources: ReadonlyMap<number, RowSource>
  opened: number | null
  onCite(number: number): void
}

/** The answer's prose as React elements, never as HTML (ADR 0022); a citation is a button only
 * when its source arrived. */
export function Prose({ pieces, sources, opened, onCite }: Readonly<Props>) {
  const inline = (each: Inline, index: number) => {
    if (each.kind === 'text') {
      return each.bold ? <strong key={index}>{each.text}</strong> : each.text
    }
    if (!sources.has(each.number)) {
      return <sup key={index}>[{each.number}]</sup>
    }
    return (
      <sup key={index}>
        <button
          type="button"
          className="cite"
          aria-label={`Source ${each.number}`}
          aria-pressed={opened === each.number}
          onClick={() => onCite(each.number)}
        >
          {each.number}
        </button>
      </sup>
    )
  }

  return (
    <div className="prose">
      {blocksOf(pieces).map((block, index) =>
        block.kind === 'paragraph' ? (
          <p key={index}>{block.inlines.map(inline)}</p>
        ) : (
          <ul key={index}>
            {block.items.map((item, itemIndex) => (
              <li key={itemIndex}>{item.map(inline)}</li>
            ))}
          </ul>
        ),
      )}
    </div>
  )
}
