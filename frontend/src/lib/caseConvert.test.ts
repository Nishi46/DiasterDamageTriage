import { describe, expect, it } from 'vitest'
import { keysToCamel, keysToSnake } from './caseConvert'

describe('keysToCamel', () => {
  it('converts nested object and array keys', () => {
    const input = {
      queue_stats: { failed_jobs: 1 },
      reports: [{ report_id: 'a', photo_urls: ['x_y'] }],
    }
    expect(keysToCamel(input)).toEqual({
      queueStats: { failedJobs: 1 },
      reports: [{ reportId: 'a', photoUrls: ['x_y'] }],
    })
  })

  it('leaves null, Date and primitive values alone', () => {
    const date = new Date('2026-01-01T00:00:00Z')
    const out = keysToCamel({ deleted_at: null, created_at: date, some_count: 3, label_text: 'a_b' }) as Record<
      string,
      unknown
    >
    expect(out).toEqual({ deletedAt: null, createdAt: date, someCount: 3, labelText: 'a_b' })
    expect(out.createdAt).toBe(date)
    expect(keysToCamel(null)).toBeNull()
    expect(keysToCamel('snake_value')).toBe('snake_value')
    expect(keysToCamel(42)).toBe(42)
  })
})

describe('keysToSnake', () => {
  it('converts nested object and array keys', () => {
    const input = { reportId: 'a', location: { lngLat: [1, 2] }, items: [{ damageType: 'flood' }] }
    expect(keysToSnake(input)).toEqual({
      report_id: 'a',
      location: { lng_lat: [1, 2] },
      items: [{ damage_type: 'flood' }],
    })
  })

  it('round-trips with keysToCamel', () => {
    const snake = { expected_version: 2, work_order: { assigned_to: null } }
    expect(keysToSnake(keysToCamel(snake))).toEqual(snake)
  })
})
