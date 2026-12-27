import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { EditedChip, SourceBadge } from './SourceBadge'

describe('SourceBadge', () => {
  it('llm badge says check before approving, with an icon', () => {
    const { container } = render(<SourceBadge source="llm" edited={false} />)
    expect(screen.getByText('AI-drafted — check before approving')).toBeInTheDocument()
    expect(container.querySelector('svg')).toHaveAttribute('aria-hidden', 'true')
    expect(container.firstChild).toHaveAttribute('data-source', 'llm')
  })

  it('template badge says AI drafting was unavailable, with an icon', () => {
    const { container } = render(<SourceBadge source="template" edited={false} />)
    expect(screen.getByText('Template — AI drafting unavailable')).toBeInTheDocument()
    expect(container.querySelector('svg')).toBeInTheDocument()
  })

  it('adds "· edited" after the dispatcher edits the description', () => {
    render(<SourceBadge source="llm" edited />)
    expect(screen.getByText('AI-drafted — check before approving · edited')).toBeInTheDocument()
  })

  it('every state has distinct text, never colour alone', () => {
    const texts = (['llm', 'template'] as const).flatMap((source) =>
      [false, true].map((edited) => {
        const { container, unmount } = render(<SourceBadge source={source} edited={edited} />)
        const text = container.textContent
        unmount()
        return text
      }),
    )
    expect(new Set(texts).size).toBe(4)
  })
})

describe('EditedChip', () => {
  it('shows "Edited" and carries the description by id', () => {
    render(<EditedChip descriptionId="d1" />)
    expect(screen.getByText('Edited')).toBeInTheDocument()
    expect(document.getElementById('d1')).toHaveTextContent(
      'You changed this. Refreshing the draft keeps your version.',
    )
  })
})
