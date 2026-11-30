import type { Piece } from './answer.ts'

export type Inline =
  { kind: 'text'; text: string; bold: boolean } | { kind: 'citation'; number: number }

/** The only shapes an answer takes (ADR 0022): anything else, HTML or a link included, is text. */
export type Block =
  | { kind: 'paragraph'; inlines: readonly Inline[] }
  | { kind: 'bullets'; items: readonly (readonly Inline[])[] }

type Line = readonly Piece[]
type Token = Piece | { kind: 'bold' }

const BULLET = /^\s*[-*•]\s+/
const BOLD = '**'

/**
 * The answer's blocks: lines separated by a blank line make paragraphs, and lines that start
 * with a bullet make a list. `**` around text makes it bold within its paragraph or item; one
 * left open, as while it streams, stays as typed.
 */
export function blocksOf(pieces: readonly Piece[]): readonly Block[] {
  const blocks: Block[] = []
  let paragraph: Piece[] | null = null
  let items: Line[] | null = null
  const close = () => {
    if (paragraph !== null) {
      blocks.push({ kind: 'paragraph', inlines: inlinesOf(paragraph) })
    }
    if (items !== null) {
      blocks.push({ kind: 'bullets', items: items.map(inlinesOf) })
    }
    paragraph = null
    items = null
  }
  for (const line of linesOf(pieces)) {
    const item = bulletItem(line)
    if (isBlank(line)) {
      close()
    } else if (item !== null) {
      if (items === null) {
        close()
        items = []
      }
      items.push(item)
    } else if (paragraph === null) {
      close()
      paragraph = [...line]
    } else {
      paragraph.push({ kind: 'text', text: ' ' }, ...line)
    }
  }
  close()
  return blocks
}

function linesOf(pieces: readonly Piece[]): Line[] {
  const lines: Piece[][] = [[]]
  for (const piece of pieces) {
    if (piece.kind === 'citation') {
      lines.at(-1)?.push(piece)
      continue
    }
    const [first = '', ...rest] = piece.text.split('\n')
    lines.at(-1)?.push({ kind: 'text', text: first })
    for (const text of rest) {
      lines.push([{ kind: 'text', text }])
    }
  }
  return lines
}

function isBlank(line: Line): boolean {
  return line.every((piece) => piece.kind === 'text' && piece.text.trim() === '')
}

/** The line without its bullet, or null when it does not start with one. */
function bulletItem(line: Line): Line | null {
  const [first, ...rest] = line
  if (first?.kind !== 'text' || !BULLET.test(first.text)) {
    return null
  }
  return [{ kind: 'text', text: first.text.replace(BULLET, '') }, ...rest]
}

function inlinesOf(line: Line): readonly Inline[] {
  const tokens = tokensOf(line)
  const markers = tokens.filter((token) => token.kind === 'bold').length
  const unpaired = markers % 2 === 1 ? tokens.findLastIndex((token) => token.kind === 'bold') : -1
  const inlines: Inline[] = []
  let bold = false
  tokens.forEach((token, index) => {
    if (token.kind === 'citation') {
      inlines.push(token)
    } else if (token.kind === 'text' || index === unpaired) {
      appendText(inlines, token.kind === 'text' ? token.text : BOLD, bold)
    } else {
      bold = !bold
    }
  })
  return inlines
}

function tokensOf(line: Line): Token[] {
  return line.flatMap((piece): Token[] => {
    if (piece.kind === 'citation') {
      return [piece]
    }
    return piece.text
      .split(BOLD)
      .flatMap((text, index): Token[] =>
        index === 0 ? [{ kind: 'text', text }] : [{ kind: 'bold' }, { kind: 'text', text }],
      )
  })
}

/** Next to text of the same weight, text joins it, so a sentence streamed in pieces stays one. */
function appendText(inlines: Inline[], text: string, bold: boolean) {
  if (text === '') {
    return
  }
  const last = inlines.at(-1)
  if (last?.kind === 'text' && last.bold === bold) {
    inlines[inlines.length - 1] = { kind: 'text', text: last.text + text, bold }
  } else {
    inlines.push({ kind: 'text', text, bold })
  }
}
