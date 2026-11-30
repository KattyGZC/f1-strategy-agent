import { describe, expect, it } from 'vitest'

import type { Piece } from './answer.ts'
import { blocksOf, type Inline } from './prose.ts'

const text = (value: string): Piece => ({ kind: 'text', text: value })
const cite = (number: number): Piece => ({ kind: 'citation', number })
const plain = (value: string): Inline => ({ kind: 'text', text: value, bold: false })
const bold = (value: string): Inline => ({ kind: 'text', text: value, bold: true })

describe('blocksOf', () => {
  it('reads nothing as no block', () => {
    expect(blocksOf([])).toEqual([])
    expect(blocksOf([text('\n \n')])).toEqual([])
  })

  it('makes a paragraph of the lines between blank lines, joined by a space', () => {
    expect(blocksOf([text('Hamilton won.\nFrom P2.\n\nNorris was third.')])).toEqual([
      { kind: 'paragraph', inlines: [plain('Hamilton won. From P2.')] },
      { kind: 'paragraph', inlines: [plain('Norris was third.')] },
    ])
  })

  it('makes a list of the lines that start with a bullet', () => {
    expect(
      blocksOf([text('Stints:\n- Medium, laps 1 to 18\n* Hard\n• Soft\nThat is all.')]),
    ).toEqual([
      { kind: 'paragraph', inlines: [plain('Stints:')] },
      {
        kind: 'bullets',
        items: [[plain('Medium, laps 1 to 18')], [plain('Hard')], [plain('Soft')]],
      },
      { kind: 'paragraph', inlines: [plain('That is all.')] },
    ])
  })

  it('keeps each citation at the point it cites, across lines and items', () => {
    expect(
      blocksOf([text('Hamilton won'), cite(1), text('.\n- P2'), cite(2), text('\n'), cite(3)]),
    ).toEqual([
      {
        kind: 'paragraph',
        inlines: [plain('Hamilton won'), { kind: 'citation', number: 1 }, plain('.')],
      },
      { kind: 'bullets', items: [[plain('P2'), { kind: 'citation', number: 2 }]] },
      { kind: 'paragraph', inlines: [{ kind: 'citation', number: 3 }] },
    ])
  })

  it('makes text between pairs of ** bold, even when a citation is inside', () => {
    expect(blocksOf([text('**Hamilton**'), text(' won **from'), cite(1), text(' P2**.')])).toEqual([
      {
        kind: 'paragraph',
        inlines: [
          bold('Hamilton'),
          plain(' won '),
          bold('from'),
          { kind: 'citation', number: 1 },
          bold(' P2'),
          plain('.'),
        ],
      },
    ])
  })

  it('leaves a ** still open, as while it streams, as typed', () => {
    expect(blocksOf([text('**Hamilton** won **from P')])).toEqual([
      { kind: 'paragraph', inlines: [bold('Hamilton'), plain(' won **from P')] },
    ])
  })

  it('keeps HTML, links and headings as the plain text they are', () => {
    const typed = '# Result\n<b onclick="x()">Hamilton</b> [won](https://example.com)'

    expect(blocksOf([text(typed)])).toEqual([
      {
        kind: 'paragraph',
        inlines: [plain('# Result <b onclick="x()">Hamilton</b> [won](https://example.com)')],
      },
    ])
  })
})
