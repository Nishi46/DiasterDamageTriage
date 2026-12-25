import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { formatClockTime } from '../../lib/incidentLabels'
import {
  EVENT_CREATE,
  EVENT_MERGE_2,
  EVENT_MERGE_3,
  REPORT_1,
  REPORT_2,
  REPORT_3,
  T_REPORT_2,
  makeDetail,
  makeReport,
  succeeded,
} from '../../test/incidentDetailFixtures'
import type { IncidentReport } from '../../types/incident'
import { ReportCard, type ReportCardProps } from './ReportCard'

const DETAIL = makeDetail()

function renderCard(report: IncidentReport, props: Partial<ReportCardProps> = {}) {
  const handlers = { onToggle: vi.fn(), onUndo: vi.fn() }
  render(
    <ReportCard
      report={report}
      number={DETAIL.reports.findIndex((r) => r.id === report.id) + 1 || 1}
      reports={DETAIL.reports}
      history={DETAIL.history}
      centroid={DETAIL.centroid}
      minConfidence={0.4}
      selectable
      selected={false}
      undoEvent={null}
      {...handlers}
      {...props}
    />,
  )
  return { ...handlers, card: screen.getByRole('article') }
}

describe('ReportCard', () => {
  it('shows the default card: number, time, words, read-as line, summary and location', () => {
    const { card } = renderCard(REPORT_2)

    expect(within(card).getByRole('heading', { level: 3, name: 'Report 2' })).toBeInTheDocument()
    expect(card).toHaveTextContent(`Report 2 · ${formatClockTime(T_REPORT_2)}`)
    expect(card).not.toHaveTextContent('received')
    expect(card).toHaveTextContent('Joined because: 61 m from report 1 · 84% similar · 3 min after it')
    expect(card).toHaveTextContent('“There’s a tree blocking Main by the school”')
    expect(card).toHaveTextContent('Read as')
    expect(card).toHaveTextContent('Fallen tree')
    expect(card).toHaveTextContent('High severity')
    expect(card).toHaveTextContent('Road blocked')
    expect(card).not.toHaveTextContent('Live wire')
    expect(card).toHaveTextContent('86% sure')
    expect(card).toHaveTextContent('Model summary: “Tree blocking Main St by the school.”')
    expect(card).toHaveTextContent(/±12 m · GPS · \d+ m from the incident centre/)
    expect(within(card).getByRole('img', { name: `Photo from report 2, sent at ${formatClockTime(T_REPORT_2)}: Tree blocking Main St by the school.` })).toBeInTheDocument()
  })

  it('names the checkbox after the report and toggles it from the header', async () => {
    const user = userEvent.setup()
    const { onToggle, card } = renderCard(REPORT_2)

    const checkbox = within(card).getByRole('checkbox', { name: 'Select report 2: Tree blocking Main St by the school.' })
    await user.click(checkbox)
    expect(onToggle).toHaveBeenCalledTimes(1)
    expect(onToggle).toHaveBeenCalledWith('r2')

    await user.click(within(card).getByRole('heading', { name: 'Report 2' }))
    expect(onToggle).toHaveBeenCalledTimes(2)
  })

  it('shows the selected state', () => {
    const { card } = renderCard(REPORT_2, { selected: true })
    expect(card).toHaveClass('selected')
    expect(within(card).getByRole('checkbox')).toBeChecked()
  })

  it('adds the received time when it is more than a minute after sending', () => {
    const { card } = renderCard(makeReport({ submittedAt: '2026-12-22T14:05:00Z', receivedAt: '2026-12-22T14:07:30Z' }))
    expect(card).toHaveTextContent(`received ${formatClockTime('2026-12-22T14:07:30Z')}`)
  })

  it('reads "First report" on the first card', () => {
    const { card } = renderCard(REPORT_1)
    expect(card).toHaveTextContent('First report')
  })

  it('offers the undo link when the merge can be undone', async () => {
    const user = userEvent.setup()
    const { onUndo, card } = renderCard(REPORT_3, { undoEvent: EVENT_MERGE_3 })

    await user.click(within(card).getByRole('button', { name: `Undo this merge (${formatClockTime(EVENT_MERGE_3.createdAt)})` }))
    expect(onUndo).toHaveBeenCalledWith(EVENT_MERGE_3)
  })

  it('says "No words — photo only." without text', () => {
    const { card } = renderCard(REPORT_3)
    expect(card).toHaveTextContent('No words — photo only.')
  })

  it('leaves the photo out when there is none', () => {
    const { card } = renderCard(makeReport({ photoUrl: null }))
    expect(within(card).queryByRole('img')).not.toBeInTheDocument()
  })

  it('shows a pending extraction as busy', () => {
    const { card } = renderCard(makeReport({ extraction: { status: 'pending' } }))
    expect(card).toHaveTextContent('Analysing…')
    expect(card.querySelector('[aria-busy="true"]')).not.toBeNull()
    expect(within(card).getByRole('checkbox', { name: /^Select report 1: Huge tree down/ })).toBeInTheDocument()
  })

  it('shows a failed extraction, keeping words and photo', () => {
    const { card } = renderCard(makeReport({ extraction: { status: 'failed' } }))
    expect(card).toHaveTextContent('Couldn’t analyse this report.')
    expect(card).toHaveTextContent('Huge tree down')
    expect(within(card).getByRole('img')).toBeInTheDocument()
  })

  it('shows the low-confidence line with the threshold', () => {
    const { card } = renderCard(makeReport({ extraction: succeeded({ confidence: 0.32, lowConfidence: true }) }))
    expect(card).toHaveTextContent('32% sure')
    expect(card).toHaveTextContent('Too unsure to classify (below 40%) — treated as unclassified.')
  })

  it('leaves out the certainty when the model gave none', () => {
    const { card } = renderCard(makeReport({ extraction: succeeded({ confidence: null }) }))
    expect(card).not.toHaveTextContent('sure')
    expect(card).toHaveTextContent('High severity · Road blocked')
  })

  it('copes with missing hazard keys or no hazards at all', () => {
    const { card } = renderCard(makeReport({ extraction: succeeded({ hazards: { liveWire: true } }) }))
    expect(card).toHaveTextContent('High severity · Live wire · 86% sure')
  })

  it('copes with null hazards', () => {
    const { card } = renderCard(makeReport({ extraction: succeeded({ hazards: null }) }))
    expect(card).toHaveTextContent('High severity · 86% sure')
  })

  it('shows the emergency chip on a flagged report', () => {
    const { card } = renderCard(makeReport({ extraction: succeeded({ peopleInDanger: true }) }))
    expect(card).toHaveTextContent('May be an emergency')
  })

  it('lists every true hazard as words', () => {
    const { card } = renderCard(
      makeReport({
        extraction: succeeded({
          hazards: { roadBlocked: false, liveWire: true, structureHit: true, vehicleInvolved: true, waterDepth: 'deep' },
        }),
      }),
    )
    expect(card).toHaveTextContent('Live wire · Structure hit · Vehicle involved · Water deep')
  })

  it('hides the checkbox and the undo link when not selectable (closed, or the only report)', () => {
    const { card } = renderCard(REPORT_3, { selectable: false, undoEvent: null })
    expect(within(card).queryByRole('checkbox')).not.toBeInTheDocument()
    expect(within(card).queryByRole('button', { name: /Undo/ })).not.toBeInTheDocument()
  })

  it('uses the history to explain a report with no merge evidence', () => {
    const { card } = renderCard(REPORT_1, { history: [EVENT_MERGE_2, EVENT_CREATE] })
    expect(card).toHaveTextContent('First report')
  })
})
