import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it } from 'vitest'
import { formatClockTime } from '../../lib/incidentLabels'
import { installMatchMedia, type FakeMediaQuery } from '../../test/matchMedia'
import { T_DRAFTED, makeIncidentNow, makeWorkOrder } from '../../test/workOrderFixtures'
import type { IncidentNow, WorkOrder } from '../../types/workOrder'
import { FactsPanel } from './FactsPanel'

let media: FakeMediaQuery

function renderPanel(order: Partial<WorkOrder> = {}, incident: Partial<IncidentNow> | null = {}) {
  return render(
    <MemoryRouter>
      <FactsPanel order={makeWorkOrder(order)} incident={incident === null ? null : makeIncidentNow(incident)} />
    </MemoryRouter>,
  )
}

beforeEach(() => {
  media = installMatchMedia(false)
})

describe('FactsPanel at 1440 px', () => {
  it('is a labelled, focusable scroll region with the drafted facts', () => {
    renderPanel()
    const region = screen.getByRole('region', { name: 'Facts from the incident' })
    expect(region).toHaveAttribute('tabindex', '0')
    expect(within(region).getByText(`From the incident · at ${formatClockTime(T_DRAFTED)}`)).toBeInTheDocument()
    expect(within(region).getAllByText('82')[0]).toBeInTheDocument()
    expect(within(region).getByText('High')).toBeInTheDocument()
    expect(within(region).getByText('Fallen tree', { selector: 'span' })).toBeInTheDocument()
    expect(within(region).getByText('Road blocked')).toBeInTheDocument()
    expect(within(region).getByRole('rowheader', { name: 'Road is blocked' })).toBeInTheDocument()
  })

  it('shows the location to 4 decimals with its accuracy and source, and links to the map', () => {
    renderPanel()
    expect(screen.getByText('37.6624, -121.8747 · ±35 m · GPS')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open in map' })).toHaveAttribute('href', '/dispatch?incident=inc-6f1')
  })

  it('shows hazards in words, including water depth, or none', () => {
    renderPanel({
      hazards: { roadBlocked: true, liveWire: true, structureHit: false, vehicleInvolved: false, waterDepth: 'deep' },
    })
    expect(screen.getByText('Road blocked · Live wire · Deep water')).toBeInTheDocument()
  })

  it('says no hazards were reported', () => {
    renderPanel({
      hazards: { roadBlocked: false, liveWire: false, structureHit: false, vehicleInvolved: false, waterDepth: 'none' },
    })
    expect(screen.getByText('No hazards reported')).toBeInTheDocument()
  })

  it('no location: says it needs confirming, with no map link', () => {
    renderPanel({ location: null, radiusM: null }, { location: null })
    expect(screen.getByText('Location needs confirming')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Open in map' })).not.toBeInTheDocument()
  })

  it('shows the live line, with the changed part bold', () => {
    renderPanel({ incidentReportCount: 3 }, { reportCount: 4 })
    const line = screen.getByTestId('live-line')
    expect(line).toHaveTextContent('Incident inc… · Open · 4 reports')
    expect(within(line).getByText('4 reports').tagName).toBe('STRONG')
    expect(line.querySelectorAll('strong')).toHaveLength(1)
    expect(screen.getByRole('link', { name: 'Go to incident' })).toHaveAttribute(
      'href',
      '/dispatch/incident?id=inc-6f1',
    )
  })

  it('bolds a status that is no longer open', () => {
    renderPanel({}, { status: 'closed' })
    expect(within(screen.getByTestId('live-line')).getByText('Closed').tagName).toBe('STRONG')
  })

  it('says who wrote the description', () => {
    renderPanel()
    expect(screen.getByText('gemini-3.5-flash-lite (prompt wo-v1)')).toBeInTheDocument()
  })

  it('says the template wrote it', () => {
    renderPanel({ descriptionSource: 'template', descriptionModel: null, promptVersion: null })
    expect(screen.getByText('the fallback template')).toBeInTheDocument()
  })

  it('says the incident no longer exists when it is gone, with no link to it', () => {
    renderPanel({}, null)
    expect(screen.getByTestId('live-line')).toHaveTextContent('The incident no longer exists.')
    expect(screen.queryByRole('link', { name: 'Go to incident' })).not.toBeInTheDocument()
    expect(screen.getByText('37.6624, -121.8747 · ±35 m')).toBeInTheDocument()
  })

  it("shows the drafted radius only when the incident's source is now 'none'", () => {
    renderPanel({}, { locationSource: 'none' })
    expect(screen.getByText('37.6624, -121.8747 · ±35 m')).toBeInTheDocument()
    expect(screen.queryByText(/Location unknown/)).not.toBeInTheDocument()
  })

  it("names the incident's current source next to the drafted radius", () => {
    renderPanel({}, { locationSource: 'exif' })
    expect(screen.getByText('37.6624, -121.8747 · ±35 m · from photo')).toBeInTheDocument()
  })
})

describe('FactsPanel at 375 px', () => {
  beforeEach(() => {
    media.setMatches(true)
  })

  it('collapses into an accordion whose summary carries the live report count', () => {
    renderPanel({ incidentReportCount: 3 }, { reportCount: 4 })
    const summary = screen.getByText('From the incident (82 High · Fallen tree · 4 reports)')
    expect(summary.tagName).toBe('SUMMARY')
    expect(summary.closest('details')).not.toHaveAttribute('open')
    expect(screen.getByRole('region', { name: 'Facts from the incident' })).not.toHaveAttribute('tabindex')
  })

  it('uses the drafted report count in the summary when the incident is gone', () => {
    renderPanel({ incidentReportCount: 3 }, null)
    expect(screen.getByText('From the incident (82 High · Fallen tree · 3 reports)')).toBeInTheDocument()
  })

  it('says Not ranked in the summary for an unranked order', () => {
    renderPanel({ priority: null, damageType: null, priorityReasons: [] }, { reportCount: 1 })
    expect(screen.getByText('From the incident (Not ranked · Unclassified · 1 report)')).toBeInTheDocument()
  })
})
