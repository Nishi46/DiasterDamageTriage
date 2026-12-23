import { describe, expect, it } from 'vitest'
import { formatAge, formatClockTime, locationSpoken, locationText } from './incidentLabels'

describe('locationText', () => {
  it.each([
    ['gps', 12, '±12 m · GPS'],
    ['exif', 50, '±50 m · from photo'],
    ['manual', 30, '±30 m · pin placed'],
    ['landmark', 120, '±120 m · landmark'],
    ['none', null, 'Location unknown'],
  ] as const)('%s ±%s → %s', (source, radius, text) => {
    expect(locationText(source, radius)).toBe(text)
  })

  it('rounds the radius and drops it when missing', () => {
    expect(locationText('gps', 34.6)).toBe('±35 m · GPS')
    expect(locationText('gps', null)).toBe('GPS')
  })

  it('treats no centroid as unknown whatever the source', () => {
    expect(locationText('gps', 12, false)).toBe('Location unknown')
  })
})

describe('locationSpoken', () => {
  it('spells out the accuracy for screen readers', () => {
    expect(locationSpoken('gps', 35)).toBe('plus or minus 35 metres from GPS')
    expect(locationSpoken('exif', 50)).toBe('plus or minus 50 metres from photo')
    expect(locationSpoken('none', null)).toBe('location unknown')
  })
})

describe('formatAge', () => {
  const now = Date.parse('2026-12-22T15:00:00Z')

  it.each([
    ['2026-12-22T14:59:40Z', 'now'],
    ['2026-12-22T14:56:00Z', '4m'],
    ['2026-12-22T13:00:00Z', '2h'],
    ['2026-12-19T15:00:00Z', '3d'],
  ])('%s → %s', (iso, text) => {
    expect(formatAge(iso, now)).toBe(text)
  })
})

describe('formatClockTime', () => {
  it('shows local hours and minutes in 24-hour form', () => {
    const date = new Date(2026, 11, 22, 9, 5)
    expect(formatClockTime(date.toISOString())).toBe('09:05')
  })
})
