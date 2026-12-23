import { describe, expect, it } from 'vitest'
import { DEFAULT_FILTER, describeFilter } from './incidentFilter'

describe('incident filter', () => {
  it('defaults to open incidents of every type and priority', () => {
    expect(DEFAULT_FILTER).toEqual({ statuses: ['open'] })
  })

  it('describes the default in the design words', () => {
    expect(describeFilter(DEFAULT_FILTER)).toBe('All types · Open · All priorities')
  })

  it('describes non-default filters', () => {
    expect(describeFilter({ damageTypes: ['downed_line'], statuses: ['open'], minPriority: 70 })).toBe(
      'Downed line or pole · Open · High only',
    )
    expect(describeFilter({ statuses: ['open', 'closed'], minPriority: 40 })).toBe(
      'All types · Open and closed · Medium and up',
    )
  })
})
