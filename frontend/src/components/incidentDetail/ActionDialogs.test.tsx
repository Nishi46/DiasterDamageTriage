import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { formatClockTime } from '../../lib/incidentLabels'
import { EVENT_MERGE_3, REPORT_2, REPORT_3, T_REPORT_2, T_REPORT_3, makeDetail, makeEvent, makeReport } from '../../test/incidentDetailFixtures'
import { SplitDialog, UndoDialog } from './ActionDialogs'

describe('SplitDialog', () => {
  it('lists the selected reports and confirms', async () => {
    const user = userEvent.setup()
    const onConfirm = vi.fn()
    render(<SplitDialog detail={makeDetail()} reportIds={['r2', 'r3']} sending={false} error={null} onConfirm={onConfirm} onCancel={vi.fn()} />)

    const dialog = screen.getByRole('dialog', { name: 'Split 2 reports into a new incident?' })
    expect(dialog).toHaveTextContent(`Report 2 · ${formatClockTime(T_REPORT_2)} · “There’s a tree blocking Main by the school”`)
    expect(dialog).toHaveTextContent(`Report 3 · ${formatClockTime(T_REPORT_3)} · photo only`)
    expect(dialog).toHaveTextContent('They won’t be merged back into this one automatically.')
    await user.click(within(dialog).getByRole('button', { name: 'Split into new incident' }))
    expect(onConfirm).toHaveBeenCalled()
  })

  it('disables both buttons while sending and says so', async () => {
    const user = userEvent.setup()
    const onConfirm = vi.fn()
    const onCancel = vi.fn()
    render(<SplitDialog detail={makeDetail()} reportIds={['r2']} sending error={null} onConfirm={onConfirm} onCancel={onCancel} />)

    const confirm = screen.getByRole('button', { name: 'Splitting…' })
    const cancel = screen.getByRole('button', { name: 'Cancel' })
    expect(confirm).toHaveAttribute('aria-disabled', 'true')
    expect(cancel).toHaveAttribute('aria-disabled', 'true')
    await user.click(confirm)
    await user.click(cancel)
    await user.keyboard('{Escape}')
    expect(onConfirm).not.toHaveBeenCalled()
    expect(onCancel).not.toHaveBeenCalled()
  })

  it('shows a 400 in an error summary and stays open', () => {
    render(
      <SplitDialog
        detail={makeDetail()}
        reportIds={['r2']}
        sending={false}
        error="Leave at least one report in this incident."
        onConfirm={vi.fn()}
        onCancel={vi.fn()}
      />,
    )
    expect(screen.getByRole('dialog')).toHaveTextContent('Leave at least one report in this incident.')
    expect(screen.getByRole('region', { name: 'There is a problem' })).toBeInTheDocument()
  })
})

describe('UndoDialog', () => {
  it('says what moves out and that they become a new incident', async () => {
    const user = userEvent.setup()
    const onConfirm = vi.fn()
    render(<UndoDialog detail={makeDetail()} event={EVENT_MERGE_3} sending={false} error={null} onConfirm={onConfirm} onCancel={vi.fn()} />)

    const dialog = screen.getByRole('dialog', { name: `Undo the merge from ${formatClockTime(EVENT_MERGE_3.createdAt)}?` })
    expect(dialog).toHaveTextContent(`Moves out:Report 3 · ${formatClockTime(T_REPORT_3)} · photo only`)
    expect(dialog).toHaveTextContent('They become a new incident.')
    expect(dialog).not.toHaveTextContent('Already gone')
    await user.click(within(dialog).getByRole('button', { name: 'Undo merge' }))
    expect(onConfirm).toHaveBeenCalled()
  })

  it('says the absorbed incident comes back, and counts reports already gone', () => {
    const absorb = makeEvent({
      id: 'e-abs',
      kind: 'merge',
      evidence: { reportIds: ['r2', 'r9'], absorbedIncidentId: '77d00000', survivorIncidentId: 'here' },
      canUndo: true,
    })
    const detail = makeDetail({
      reports: [makeReport(), { ...REPORT_2, joinedByEventId: 'e-abs' }, REPORT_3],
      history: [absorb],
    })
    render(<UndoDialog detail={detail} event={absorb} sending={false} error={null} onConfirm={vi.fn()} onCancel={vi.fn()} />)

    const dialog = screen.getByRole('dialog')
    expect(dialog).toHaveTextContent('Moves out:Report 2')
    expect(dialog).toHaveTextContent('Already gone:1 report (split off or moved since) — nothing to do')
    expect(dialog).toHaveTextContent('Incident 77d… comes back with these reports.')
  })

  it('shows Undoing… while sending', () => {
    render(<UndoDialog detail={makeDetail()} event={EVENT_MERGE_3} sending error={null} onConfirm={vi.fn()} onCancel={vi.fn()} />)
    expect(screen.getByRole('button', { name: 'Undoing…' })).toHaveAttribute('aria-disabled', 'true')
  })
})
