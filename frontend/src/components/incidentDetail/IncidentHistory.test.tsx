import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { formatClockTime } from '../../lib/incidentLabels'
import { EVENT_CREATE, EVENT_MERGE_2, EVENT_MERGE_3, makeDetail, makeEvent } from '../../test/incidentDetailFixtures'
import type { IncidentDetail } from '../../types/incident'
import { IncidentHistory } from './IncidentHistory'

function renderHistory(detail: IncidentDetail = makeDetail()) {
  const onUndo = vi.fn()
  render(
    <MemoryRouter>
      <IncidentHistory detail={detail} onUndo={onUndo} />
    </MemoryRouter>,
  )
  return { onUndo, list: screen.getByRole('list', { name: 'History' }) }
}

describe('IncidentHistory', () => {
  it('lists events newest first with time, sentence and evidence', () => {
    const { list } = renderHistory()

    const rows = within(list).getAllByRole('listitem')
    expect(rows).toHaveLength(3)
    expect(rows[0]).toHaveTextContent(formatClockTime(EVENT_MERGE_3.createdAt))
    expect(rows[0]).toHaveTextContent('Merged 1 report')
    expect(rows[0]).toHaveTextContent('34 m apart · 91% similar · 7 min apart · by the system')
    expect(rows[2]).toHaveTextContent('Incident created from 1 report')
  })

  it('names each undo button after its merge', async () => {
    const user = userEvent.setup()
    const { onUndo } = renderHistory()

    await user.click(
      screen.getByRole('button', { name: `Undo merge of 1 report from ${formatClockTime(EVENT_MERGE_2.createdAt)}` }),
    )
    expect(onUndo).toHaveBeenCalledWith(EVENT_MERGE_2)
    expect(screen.getAllByRole('button', { name: /^Undo merge of/ })).toHaveLength(2)
  })

  it('shows "Undone" instead of the button on an undone merge', () => {
    const undone = { ...EVENT_MERGE_2, canUndo: false, undoneByEventId: 'e-undo' }
    const { list } = renderHistory(makeDetail({ history: [undone, EVENT_CREATE] }))

    const row = within(list).getAllByRole('listitem')[0]
    expect(row).toHaveTextContent('Undone')
    expect(within(row).queryByRole('button')).not.toBeInTheDocument()
  })

  it('links absorbed and split rows to the other incident, with the full ID in the name', () => {
    const absorbed = makeEvent({
      id: 'e-abs',
      kind: 'merge',
      evidence: { reportIds: ['a', 'b'], absorbedIncidentId: '77d00000-full', survivorIncidentId: 'x' },
      canUndo: true,
    })
    const split = makeEvent({
      id: 'e-split',
      kind: 'split',
      actor: 'dispatcher',
      actorName: 'Sam',
      evidence: { reportIds: ['c'], newIncidentId: '9c300000-full' },
    })
    renderHistory(makeDetail({ history: [split, absorbed, EVENT_CREATE] }))

    const splitLink = screen.getByRole('link', { name: 'incident 9c300000-full' })
    expect(splitLink).toHaveTextContent('incident 9c3…')
    expect(splitLink).toHaveAttribute('href', '/dispatch/incident?id=9c300000-full')
    expect(screen.getByRole('link', { name: 'incident 77d00000-full' })).toHaveTextContent('incident 77d…')
    expect(screen.getByText(/Split 1 report into/)).toBeInTheDocument()
  })

  it('hides undo buttons on a closed incident', () => {
    renderHistory(makeDetail({ status: 'closed', closedReason: 'resolved' }))
    expect(screen.queryByRole('button', { name: /^Undo merge of/ })).not.toBeInTheDocument()
  })

  it('has a mobile accordion toggle that names the event count, and shows every event (D14)', async () => {
    const user = userEvent.setup()
    const history = Array.from({ length: 43 }, (_, i) => makeEvent({ id: `e${i}` }))
    const { list } = renderHistory(makeDetail({ history }))

    const toggle = screen.getByRole('button', { name: 'History (43 events)' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(within(list).getAllByRole('listitem')).toHaveLength(43)
    await user.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
  })
})
