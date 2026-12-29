import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { GLOSSARY } from './content.ts'
import { TermHint } from './TermHint.tsx'

describe('a term hint', () => {
  it('shows the definition only while it is open', () => {
    render(<TermHint term="pit_loss" />)
    const toggle = screen.getByRole('button', { name: 'What pit loss means' })
    const definition = document.getElementById(toggle.getAttribute('aria-controls') ?? '')
    expect(definition).toHaveTextContent(`Pit loss. ${GLOSSARY.pit_loss.definition}`)

    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(definition).not.toBeVisible()

    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(definition).toBeVisible()

    fireEvent.click(toggle)
    expect(definition).not.toBeVisible()
  })

  it('closes on Escape, and leaves Escape alone while closed', () => {
    render(<TermHint term="interval" />)
    const toggle = screen.getByRole('button', { name: 'What interval means' })

    expect(fireEvent.keyDown(toggle, { key: 'Escape' })).toBe(true)

    fireEvent.click(toggle)
    fireEvent.keyDown(toggle, { key: 'Enter' })
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    fireEvent.keyDown(toggle, { key: 'Escape' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
  })
})
