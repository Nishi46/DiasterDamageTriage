import { describe, expect, it } from 'vitest'
import { BAND_LABEL, BAND_RANK, bandKey, priorityBand } from './priority'

// The same boundary table as the backend's tests/test_incident_domain.py (task 8). Change both together.
describe('priorityBand', () => {
  it.each([
    [null, null],
    [0, 'low'],
    [39, 'low'],
    [40, 'medium'],
    [69, 'medium'],
    [70, 'high'],
    [100, 'high'],
  ] as const)('%s → %s', (priority, band) => {
    expect(priorityBand(priority)).toBe(band)
  })
})

describe('band helpers', () => {
  it('maps a null band to the not-ranked key', () => {
    expect(bandKey(null)).toBe('none')
    expect(bandKey('medium')).toBe('medium')
  })

  it('writes every band word in full', () => {
    expect(BAND_LABEL).toEqual({ high: 'High', medium: 'Medium', low: 'Low', none: 'Not ranked' })
  })

  it('ranks bands for cluster colouring, not ranked lowest', () => {
    expect(BAND_RANK.high).toBeGreaterThan(BAND_RANK.medium)
    expect(BAND_RANK.medium).toBeGreaterThan(BAND_RANK.low)
    expect(BAND_RANK.low).toBeGreaterThan(BAND_RANK.none)
  })
})
