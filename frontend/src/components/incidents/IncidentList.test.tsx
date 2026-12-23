import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { makeIncident } from '../../test/incidentFixtures'
import type { IncidentListItem } from '../../types/incident'
import { IncidentList, type SelectionOrigin } from './IncidentList'

const ITEMS: IncidentListItem[] = ['a', 'b', 'c', 'd'].map((id, index) =>
  makeIncident({ id, summary: `Summary ${id}`, createdAt: `2026-12-22T1${index}:00:00Z` }),
)

function Harness({ external }: { external?: { id: string; origin: SelectionOrigin } }) {
  const [selectedId, setSelectedId] = useState<string | null>(external?.id ?? null)
  return (
    <>
      <button type="button">before</button>
      <IncidentList
        items={ITEMS}
        selectedId={selectedId}
        selectionOrigin={external?.origin ?? 'list'}
        onSelect={setSelectedId}
      />
    </>
  )
}

function activeOptionName(): string | null {
  const listbox = screen.getByRole('listbox')
  const id = listbox.getAttribute('aria-activedescendant')
  return id ? (document.getElementById(id)?.textContent ?? null) : null
}

async function focusList() {
  const user = userEvent.setup()
  await user.tab()
  await user.tab()
  expect(screen.getByRole('listbox')).toHaveFocus()
  return user
}

describe('IncidentList keyboard model', () => {
  it('contains only options', () => {
    render(<Harness />)
    const listbox = screen.getByRole('listbox', { name: 'Incidents' })
    expect([...listbox.children].every((child) => child.getAttribute('role') === 'option')).toBe(true)
    expect(screen.getAllByRole('option')).toHaveLength(4)
  })

  it('starts the cursor on the first row when focused', async () => {
    render(<Harness />)
    await focusList()
    expect(activeOptionName()).toContain('Summary a')
  })

  it('moves with arrows and j/k without wrapping past the ends', async () => {
    render(<Harness />)
    const user = await focusList()

    await user.keyboard('{ArrowUp}')
    expect(activeOptionName()).toContain('Summary a')
    await user.keyboard('{ArrowDown}{ArrowDown}')
    expect(activeOptionName()).toContain('Summary c')
    await user.keyboard('k')
    expect(activeOptionName()).toContain('Summary b')
    await user.keyboard('jjjjj')
    expect(activeOptionName()).toContain('Summary d')
  })

  it('jumps with Home and End', async () => {
    render(<Harness />)
    const user = await focusList()

    await user.keyboard('{End}')
    expect(activeOptionName()).toContain('Summary d')
    await user.keyboard('{Home}')
    expect(activeOptionName()).toContain('Summary a')
  })

  it('selects with Space, not with arrow movement', async () => {
    render(<Harness />)
    const user = await focusList()

    await user.keyboard('{ArrowDown}')
    expect(screen.getAllByRole('option').filter((o) => o.getAttribute('aria-selected') === 'true')).toHaveLength(0)

    await user.keyboard(' ')
    const selected = screen.getAllByRole('option').filter((o) => o.getAttribute('aria-selected') === 'true')
    expect(selected).toHaveLength(1)
    expect(selected[0]).toHaveTextContent('Summary b')
  })

  // The incident page arrives with Feature 7; until then Enter selects, the same as Space.
  it('selects the active incident with Enter', async () => {
    render(<Harness />)
    const user = await focusList()

    await user.keyboard('{ArrowDown}{Enter}')
    const selected = screen.getAllByRole('option').filter((o) => o.getAttribute('aria-selected') === 'true')
    expect(selected).toHaveLength(1)
    expect(selected[0]).toHaveTextContent('Summary b')
  })

  it('selects a row on click', async () => {
    const user = userEvent.setup()
    render(<Harness />)

    await user.click(screen.getByText('Summary c'))
    expect(screen.getByText('Summary c').closest('[role="option"]')).toHaveAttribute('aria-selected', 'true')
  })

  it('scrolls a selection from the map into view without taking focus', () => {
    const scrollIntoView = vi.fn()
    Element.prototype.scrollIntoView = scrollIntoView
    render(<Harness external={{ id: 'c', origin: 'map' }} />)

    expect(screen.getByRole('listbox')).not.toHaveFocus()
    expect(scrollIntoView).toHaveBeenCalled()
    expect(scrollIntoView.mock.contexts.at(-1)).toHaveTextContent('Summary c')
    delete (Element.prototype as Partial<Element>).scrollIntoView
  })
})
