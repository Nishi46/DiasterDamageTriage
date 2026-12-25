import { describe, expect, it } from 'vitest'
import { bboxContains, bboxToMaxBounds, centerOf, distanceM, type Bbox } from './geo'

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

describe('distanceM', () => {
  it('measures two points 40 m apart along a meridian', () => {
    // One degree of latitude is about 111,195 m on the mean-radius sphere.
    const a = { lat: 37.66, lon: -121.87 }
    const b = { lat: 37.66 + 40 / 111_195, lon: -121.87 }
    expect(distanceM(a, b)).toBeGreaterThan(39.5)
    expect(distanceM(a, b)).toBeLessThan(40.5)
  })

  it('is zero for the same point', () => {
    expect(distanceM({ lat: 1, lon: 2 }, { lat: 1, lon: 2 })).toBe(0)
  })
})
