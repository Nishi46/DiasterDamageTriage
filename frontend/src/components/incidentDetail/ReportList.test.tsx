import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { EVENT_MERGE_3, REPORT_1, makeDetail } from '../../test/incidentDetailFixtures'
import type { IncidentDetail } from '../../types/incident'
import { ReportList, type ReportListProps } from './ReportList'

function renderList(detail: IncidentDetail, props: Partial<ReportListProps> = {}) {
  const handlers = { onToggle: vi.fn(), onClear: vi.fn(), onSplit: vi.fn(), onUndo: vi.fn() }
  render(<ReportList detail={detail} selected={new Set()} droppedCount={0} {...handlers} {...props} />)
  return handlers
}

describe('ReportList', () => {
  it('shows the heading, the helper text and one card per report, oldest first', () => {
    renderList(makeDetail())

    expect(screen.getByRole('heading', { level: 2, name: 'Reports (3)' })).toBeInTheDocument()
    expect(screen.getByText('Select reports to split')).toBeInTheDocument()
    expect(screen.getAllByRole('article').map((a) => within(a).getByRole('heading').textContent)).toEqual([
      'Report 1',
      'Report 2',
      'Report 3',
    ])
    expect(screen.queryByRole('toolbar')).not.toBeInTheDocument()
  })

  it('shows the toolbar with the count, Clear and Split when reports are selected', async () => {
    const user = userEvent.setup()
    const { onClear, onSplit } = renderList(makeDetail(), { selected: new Set(['r2', 'r3']) })

    const toolbar = screen.getByRole('toolbar', { name: 'Selected reports' })
    expect(toolbar).toHaveTextContent('2 of 3 reports selected')
    await user.click(within(toolbar).getByRole('button', { name: 'Clear' }))
    expect(onClear).toHaveBeenCalled()
    await user.click(within(toolbar).getByRole('button', { name: 'Split into new incident' }))
    expect(onSplit).toHaveBeenCalled()
  })

  it('disables Split with the reason when every report is selected', async () => {
    const user = userEvent.setup()
    const { onSplit } = renderList(makeDetail(), { selected: new Set(['r1', 'r2', 'r3']) })

    const split = screen.getByRole('button', { name: 'Split into new incident' })
    expect(split).toHaveAttribute('aria-disabled', 'true')
    expect(split).toHaveAccessibleDescription('Leave at least one report in this incident.')
    await user.click(split)
    expect(onSplit).not.toHaveBeenCalled()
  })

  it('hides checkboxes and helper text on a closed incident', () => {
    renderList(makeDetail({ status: 'closed', closedReason: 'resolved' }))

    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
    expect(screen.queryByText('Select reports to split')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Undo this merge/ })).not.toBeInTheDocument()
  })

  it('says there is nothing to split with one report', () => {
    renderList(makeDetail({ reports: [REPORT_1] }))

    expect(screen.getByText('One report — nothing to split.')).toBeInTheDocument()
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
  })

  it('says a closed incident has no active reports', () => {
    renderList(makeDetail({ status: 'closed', closedReason: 'duplicate', reports: [] }))
    expect(screen.getByText('No active reports — all were split or moved.')).toBeInTheDocument()
  })

  it('offers undo on the card whose merge can be undone', async () => {
    const user = userEvent.setup()
    const { onUndo } = renderList(makeDetail())

    const card = screen.getAllByRole('article')[2]
    await user.click(within(card).getByRole('button', { name: /Undo this merge/ }))
    expect(onUndo).toHaveBeenCalledWith(EVENT_MERGE_3)
  })

  it('says when selected reports moved away on reload', () => {
    renderList(makeDetail(), { selected: new Set(['r2']), droppedCount: 1 })
    expect(screen.getByText('1 selected report moved to another incident and was unselected.')).toBeInTheDocument()
  })
})
