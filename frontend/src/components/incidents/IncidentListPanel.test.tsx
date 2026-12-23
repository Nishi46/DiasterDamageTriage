import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { formatClockTime } from '../../lib/incidentLabels'
import { makeIncident } from '../../test/incidentFixtures'
import { IncidentListPanel, WAKING_AFTER_MS, type IncidentListPanelProps } from './IncidentListPanel'

const ITEMS = [makeIncident({ id: 'a', summary: 'First' }), makeIncident({ id: 'b', summary: 'Second' })]

function renderPanel(overrides: Partial<IncidentListPanelProps> = {}) {
  const props: IncidentListPanelProps = {
    status: 'ready',
    items: ITEMS,
    total: ITEMS.length,
    hasMore: false,
    loadingMore: false,
    onShowMore: vi.fn(),
    errorMessage: null,
    onRetry: vi.fn(),
    lastSuccessAt: null,
    selectedId: null,
    selectionOrigin: null,
    onSelect: vi.fn(),
    ...overrides,
  }
  render(<IncidentListPanel {...props} />)
  return props
}

function expectListboxHasOnlyOptions() {
  const listbox = screen.queryByRole('listbox')
  if (!listbox) return
  expect([...listbox.children].every((child) => child.getAttribute('role') === 'option')).toBe(true)
}

afterEach(() => {
  vi.useRealTimers()
})

describe('IncidentListPanel (map-free list states)', () => {
  it('first load: eight skeleton rows, busy, then the waking line after 5 s', () => {
    vi.useFakeTimers()
    renderPanel({ status: 'loading', items: [], total: 0 })

    const busy = screen.getByTestId('list-skeleton')
    expect(busy).toHaveAttribute('aria-busy', 'true')
    expect(busy.querySelectorAll('[data-skeleton-row]')).toHaveLength(8)
    expect(screen.queryByText(/waking up/)).not.toBeInTheDocument()

    act(() => {
      vi.advanceTimersByTime(WAKING_AFTER_MS)
    })
    expect(screen.getByText('The demo server is waking up. This can take up to a minute.')).toBeInTheDocument()
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
  })

  it('populated: rows in the listbox and Show more outside it', async () => {
    const user = userEvent.setup()
    const props = renderPanel({ total: 89, hasMore: true })

    expect(within(screen.getByRole('listbox')).getAllByRole('option')).toHaveLength(2)
    const more = screen.getByRole('button', { name: 'Show 50 more (87 left)' })
    expect(screen.getByRole('listbox')).not.toContainElement(more)
    expectListboxHasOnlyOptions()

    await user.click(more)
    expect(props.onShowMore).toHaveBeenCalled()
  })

  it('offers only what is left when fewer than 50 remain', () => {
    renderPanel({ total: 12, hasMore: true })
    expect(screen.getByRole('button', { name: 'Show 10 more (10 left)' })).toBeInTheDocument()
  })

  it('end: says how many there are', () => {
    renderPanel({ total: 2, hasMore: false })
    expect(screen.getByText("That's all 2 incidents.")).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Show .* more/ })).not.toBeInTheDocument()
  })

  it('empty: the designed none-open state with a link to the resident form', () => {
    renderPanel({ items: [], total: 0 })

    expect(screen.getByText('No open incidents. New reports will appear here automatically.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open the resident form' })).toHaveAttribute('href', '/report')
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
  })

  it('error with no rows: the message and Retry', async () => {
    const user = userEvent.setup()
    const props = renderPanel({ status: 'error', items: [], total: 0, errorMessage: 'Something went wrong.' })

    expect(screen.getByText('Something went wrong.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(props.onRetry).toHaveBeenCalled()
  })

  it('error with rows: stale rows stay, dimmed, with the time they are from', () => {
    const lastSuccessAt = new Date(2026, 11, 22, 14, 32).getTime()
    renderPanel({ status: 'error', errorMessage: 'Something went wrong.', lastSuccessAt })

    expect(screen.getByText(`Showing data from ${formatClockTime(lastSuccessAt)}`)).toBeInTheDocument()
    expect(screen.getByRole('listbox').parentElement).toHaveClass('stale')
    expect(screen.getAllByRole('option')).toHaveLength(2)
    expectListboxHasOnlyOptions()
  })
})
