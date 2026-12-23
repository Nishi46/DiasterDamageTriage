import { describe, expect, it } from 'vitest'
import { bboxContains, bboxToMaxBounds, centerOf, type Bbox } from './geo'

const PLEASANTON: Bbox = [-121.95, 37.61, -121.8, 37.71]

describe('bboxContains', () => {
  it('is true for a point inside', () => {
    expect(bboxContains(PLEASANTON, [-121.8747, 37.6624])).toBe(true)
  })

  it('is false for points outside on each side', () => {
    expect(bboxContains(PLEASANTON, [-122.0, 37.66])).toBe(false)
    expect(bboxContains(PLEASANTON, [-121.7, 37.66])).toBe(false)
    expect(bboxContains(PLEASANTON, [-121.87, 37.6])).toBe(false)
    expect(bboxContains(PLEASANTON, [-121.87, 37.72])).toBe(false)
  })

  it('includes the edges and corners', () => {
    expect(bboxContains(PLEASANTON, [-121.95, 37.61])).toBe(true)
    expect(bboxContains(PLEASANTON, [-121.8, 37.71])).toBe(true)
    expect(bboxContains(PLEASANTON, [-121.95, 37.66])).toBe(true)
  })

  it('is false for non-finite coordinates', () => {
    expect(bboxContains(PLEASANTON, [Number.NaN, 37.66])).toBe(false)
  })
})

describe('bboxToMaxBounds', () => {
  it('uses MapLibre order [[minLon, minLat], [maxLon, maxLat]]', () => {
    expect(bboxToMaxBounds(PLEASANTON)).toEqual([
      [-121.95, 37.61],
      [-121.8, 37.71],
    ])
  })
})

describe('centerOf', () => {
  it('returns the middle of the box as [lon, lat]', () => {
    const [lon, lat] = centerOf(PLEASANTON)
    expect(lon).toBeCloseTo(-121.875)
    expect(lat).toBeCloseTo(37.66)
  })
})
