import { describe, expect, it } from 'vitest'
import { T_DRAFTED, makeIncidentNow, makeWorkOrder } from '../test/workOrderFixtures'
import { formatClockTime } from './incidentLabels'
import { staleKind, staleSummary } from './workOrderStale'

const AT = formatClockTime(T_DRAFTED)

describe('staleSummary (D14: the report count or a generic line)', () => {
  it('names the report-count change', () => {
    expect(staleSummary(makeWorkOrder({ incidentReportCount: 3 }), makeIncidentNow({ reportCount: 4 }))).toBe(
      `This draft is out of date. Since ${AT}: 3 reports → 4 reports.`,
    )
  })

  it('uses singular words for one report', () => {
    expect(staleSummary(makeWorkOrder({ incidentReportCount: 1 }), makeIncidentNow({ reportCount: 2 }))).toBe(
      `This draft is out of date. Since ${AT}: 1 report → 2 reports.`,
    )
  })

  it('falls back to the generic line when the count is the same', () => {
    expect(staleSummary(makeWorkOrder(), makeIncidentNow({ priority: 90 }))).toBe(
      `The incident changed since ${AT}.`,
    )
  })
})

describe('staleSummary when the incident is gone', () => {
  it('uses the generic line', () => {
    expect(staleSummary(makeWorkOrder(), null)).toBe(`The incident changed since ${AT}.`)
  })
})

describe('staleKind', () => {
  it('is the reason for a draft', () => {
    expect(staleKind(makeWorkOrder({ isStale: true, staleReason: 'INCIDENT_MERGED' }))).toBe('INCIDENT_MERGED')
  })

  it('is null for a fresh draft', () => {
    expect(staleKind(makeWorkOrder())).toBeNull()
  })

  it('is null for a decided order, which is never stale', () => {
    expect(staleKind(makeWorkOrder({ status: 'approved', staleReason: 'INCIDENT_CHANGED', isStale: true }))).toBeNull()
  })
})
