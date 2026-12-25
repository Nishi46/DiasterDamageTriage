import { QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import * as incidentsApi from '../../api/incidents'
import { ApiError } from '../../lib/api'
import { formatClockTime } from '../../lib/incidentLabels'
import { testQueryClient } from '../../test/dispatchHarness'
import { makeDetail } from '../../test/incidentDetailFixtures'
import { makeIncident, makeRanked, toMapPoint } from '../../test/incidentFixtures'
import { IncidentPreview, type PreviewContent } from './IncidentPreview'

function Providers({ children }: { children: ReactNode }) {
  return (
    <QueryClientProvider client={testQueryClient()}>
      <MemoryRouter>{children}</MemoryRouter>
    </QueryClientProvider>
  )
}

function renderPreview(content: PreviewContent, onClose = vi.fn()) {
  const { unmount } = render(
    <Providers>
      <IncidentPreview content={content} onClose={onClose} />
    </Providers>,
  )
  return { onClose, unmount, card: screen.getByRole('region', { name: 'Incident preview' }) }
}

function reasonRows(card: HTMLElement): string[] {
  return within(card)
    .getAllByRole('row')
    .map((row) => row.textContent ?? '')
}

describe('IncidentPreview', () => {
  it('shows every reason in stored order with its points, and the total', () => {
    const { card } = renderPreview({ kind: 'item', item: makeRanked() })

    expect(reasonRows(card)).toEqual([
      'Road is blocked+30',
      'Fallen tree+25',
      '3 reports+15',
      'School nearby+12',
      'Priority82',
    ])
    expect(within(card).getByText('Why it ranks here')).toBeInTheDocument()
  })

  it('shows the capped total', () => {
    const item = makeRanked({
      priority: 100,
      priorityCapped: true,
      priorityReasons: [
        { code: 'A', label: 'Live wire', points: 60 },
        { code: 'B', label: 'Road is blocked', points: 52 },
      ],
    })
    const { card } = renderPreview({ kind: 'item', item })

    expect(within(card).getByText('100 (capped from 112)')).toBeInTheDocument()
  })

  it('shows the not-ranked state with no reasons (week 1: every incident)', () => {
    const { card } = renderPreview({ kind: 'item', item: makeIncident() })

    expect(card).toHaveTextContent('Not ranked')
    expect(card).toHaveTextContent('Not ranked yet.')
    expect(within(card).queryAllByRole('row')).toHaveLength(0)
  })

  it('shows the flag provenance only when flagged', () => {
    const provenance = /A model read this from the report text; it doesn't change the rank./
    const { card } = renderPreview({ kind: 'item', item: makeRanked({ peopleInDanger: true }) })
    expect(card).toHaveTextContent('May be an emergency')
    expect(card).toHaveTextContent(provenance)

    render(
      <Providers>
        <IncidentPreview content={{ kind: 'item', item: makeRanked({ id: 'x' }) }} onClose={() => {}} />
      </Providers>,
    )
    const second = screen.getAllByRole('region', { name: 'Incident preview' })[1]
    expect(second).not.toHaveTextContent(provenance)
  })

  it('shows summary, location, reports and the update time', () => {
    const item = makeRanked()
    const { card } = renderPreview({ kind: 'item', item })

    expect(card).toHaveTextContent('Large oak across both lanes of Main St.')
    expect(card).toHaveTextContent(`±35 m · GPS · 3 reports · updated ${formatClockTime(item.updatedAt)}`)
  })

  it('says "Closed" after the badge', () => {
    const { card } = renderPreview({ kind: 'item', item: makeRanked({ status: 'closed' }) })

    expect(within(card).getByText('Closed')).toBeInTheDocument()
  })

  it('links Open incident to the incident page, for a row and for a pin', () => {
    for (const content of [
      { kind: 'item', item: makeRanked({ id: 'abc' }) },
      { kind: 'point', point: toMapPoint(makeRanked({ id: 'abc' })) },
    ] as const) {
      const { card, unmount } = renderPreview(content)
      expect(within(card).getByRole('link', { name: 'Open incident' })).toHaveAttribute('href', '/dispatch/incident?id=abc')
      unmount()
    }
  })

  it('closes with the X button', async () => {
    const user = userEvent.setup()
    const { onClose, card } = renderPreview({ kind: 'item', item: makeRanked() })

    await user.click(within(card).getByRole('button', { name: 'Close preview' }))
    expect(onClose).toHaveBeenCalled()
  })

  it('says a vanished incident was merged, linking to the survivor', async () => {
    vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(makeDetail({ id: 'survivor', redirectedFrom: 'gone-1' }))
    const { card } = renderPreview({ kind: 'gone', id: 'gone-1' })

    expect(await within(card).findByText('This incident was merged into another one.')).toBeInTheDocument()
    expect(within(card).getByRole('link', { name: 'View the merged incident' })).toHaveAttribute(
      'href',
      '/dispatch/incident?id=survivor',
    )
    expect(incidentsApi.getIncident).toHaveBeenCalledWith('gone-1', expect.anything())
  })

  it('shows a vanished incident that was closed, with Open incident', async () => {
    vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(
      makeDetail({ id: 'gone-1', status: 'closed', closedReason: 'resolved' }),
    )
    const { card } = renderPreview({ kind: 'gone', id: 'gone-1' })

    expect(await within(card).findByText('Closed')).toBeInTheDocument()
    expect(within(card).getByText('Fallen tree')).toBeInTheDocument()
    expect(within(card).getByRole('link', { name: 'Open incident' })).toHaveAttribute('href', '/dispatch/incident?id=gone-1')
  })

  it('keeps the fallback when the vanished incident is not found', async () => {
    vi.spyOn(incidentsApi, 'getIncident').mockRejectedValue(new ApiError('Not found.', 404, { code: 'INCIDENT_NOT_FOUND' }))
    const { card } = renderPreview({ kind: 'gone', id: 'gone-1' })

    expect(card).toHaveTextContent('This incident is no longer in this view.')
    await vi.waitFor(() => expect(incidentsApi.getIncident).toHaveBeenCalled())
    expect(card).toHaveTextContent('This incident is no longer in this view.')
    expect(within(card).queryByRole('link')).not.toBeInTheDocument()
  })

  it('shows what the map knows for a pin whose row is not loaded yet', () => {
    const point = toMapPoint(makeRanked({ id: 'p', reportCount: 2 }))
    const { card } = renderPreview({ kind: 'point', point })

    expect(card).toHaveTextContent('Fallen tree')
    expect(card).toHaveTextContent('82')
    expect(card).toHaveTextContent('2 reports')
  })
})
