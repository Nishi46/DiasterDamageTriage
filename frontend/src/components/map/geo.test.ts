import { describe, expect, it } from 'vitest'
import type { Bbox } from '../../lib/geo'
import type { IncidentMapPoint } from '../../types/incident'
import { CIRCLE_MIN_ZOOM, circlePolygon, circlesInView, haversineM, toPinFeatures } from './geo'

function point(overrides: Partial<IncidentMapPoint> = {}): IncidentMapPoint {
  return {
    id: 'p1',
    lat: 37.6624,
    lon: -121.8747,
    radiusM: 100,
    priority: null,
    priorityBand: null,
    damageType: 'flooding',
    reportCount: 1,
    ...overrides,
  }
}

const TOWN: Bbox = [-121.95, 37.61, -121.8, 37.71]

describe('circlePolygon', () => {
  it('puts every vertex 100 m ± 1 m from the centre', () => {
    const ring = circlePolygon(-121.8747, 37.6624, 100)
    expect(ring).toHaveLength(49)
    for (const [lon, lat] of ring) {
      expect(Math.abs(haversineM([-121.8747, 37.6624], [lon, lat]) - 100)).toBeLessThan(1)
    }
  })

  it('closes the ring', () => {
    const ring = circlePolygon(0, 0, 50, 16)
    expect(ring[0]).toEqual(ring.at(-1))
  })
})

describe('circlesInView', () => {
  it('draws nothing below zoom 14', () => {
    expect(circlesInView([point()], TOWN, CIRCLE_MIN_ZOOM - 0.1).features).toHaveLength(0)
  })

  it('draws a band-tagged circle for located points in view', () => {
    const result = circlesInView([point({ priorityBand: 'medium' })], TOWN, CIRCLE_MIN_ZOOM)
    expect(result.features).toHaveLength(1)
    expect(result.features[0].properties).toEqual({ id: 'p1', band: 'medium' })
    expect(result.features[0].geometry.type).toBe('Polygon')
  })

  it('skips points out of view and points with no radius', () => {
    const outside = point({ id: 'far', lon: -122.5 })
    const noRadius = point({ id: 'exact', radiusM: null })
    expect(circlesInView([outside, noRadius], TOWN, 15).features).toHaveLength(0)
  })
})

describe('toPinFeatures', () => {
  it('builds one point feature per incident with its pin image and band rank', () => {
    const result = toPinFeatures([point({ id: 'a', priority: 82, priorityBand: 'high' }), point({ id: 'b' })])

    expect(result.features.map((f) => f.properties)).toEqual([
      { id: 'a', band: 'high', bandRank: 3, icon: 'pin-high-82', sortKey: 82 },
      { id: 'b', band: 'none', bandRank: 0, icon: 'pin-none', sortKey: -1 },
    ])
    expect(result.features[0].geometry).toEqual({ type: 'Point', coordinates: [-121.8747, 37.6624] })
  })
})
