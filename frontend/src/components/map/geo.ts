import { bboxContains, type Bbox, type LngLat } from '../../lib/geo'
import { BAND_RANK, bandKey, type BandKey } from '../../lib/priority'
import type { IncidentMapPoint } from '../../types/incident'
import { pinImageId } from './pinImages'

// Uncertainty circles show from street level; below it, a pin covers more ground than most radii (design, Screen F).
export const CIRCLE_MIN_ZOOM = 14

const EARTH_RADIUS_M = 6_371_008.8

export interface PinProperties {
  id: string
  band: BandKey
  bandRank: number
  icon: string
  // Higher draws on top; unranked lowest.
  sortKey: number
}

export interface PointFeature<P> {
  type: 'Feature'
  geometry: { type: 'Point'; coordinates: LngLat }
  properties: P
}

export interface PolygonFeature<P> {
  type: 'Feature'
  geometry: { type: 'Polygon'; coordinates: LngLat[][] }
  properties: P
}

export interface FeatureCollection<F> {
  type: 'FeatureCollection'
  features: F[]
}

export type PinCollection = FeatureCollection<PointFeature<PinProperties>>
export type CircleCollection = FeatureCollection<PolygonFeature<{ id: string; band: BandKey }>>

const toRad = (deg: number) => (deg * Math.PI) / 180
const toDeg = (rad: number) => (rad * 180) / Math.PI

export function haversineM([lon1, lat1]: LngLat, [lon2, lat2]: LngLat): number {
  const dLat = toRad(lat2 - lat1)
  const dLon = toRad(lon2 - lon1)
  const a = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2
  return 2 * EARTH_RADIUS_M * Math.asin(Math.sqrt(a))
}

// A closed ring of `steps` + 1 points, each `radiusM` from the centre along a great circle.
export function circlePolygon(lon: number, lat: number, radiusM: number, steps = 48): LngLat[] {
  const angular = radiusM / EARTH_RADIUS_M
  const lat1 = toRad(lat)
  const lon1 = toRad(lon)
  const ring: LngLat[] = []
  for (let i = 0; i < steps; i += 1) {
    const bearing = (2 * Math.PI * i) / steps
    const lat2 = Math.asin(Math.sin(lat1) * Math.cos(angular) + Math.cos(lat1) * Math.sin(angular) * Math.cos(bearing))
    const lon2 =
      lon1 +
      Math.atan2(Math.sin(bearing) * Math.sin(angular) * Math.cos(lat1), Math.cos(angular) - Math.sin(lat1) * Math.sin(lat2))
    ring.push([toDeg(lon2), toDeg(lat2)])
  }
  ring.push(ring[0])
  return ring
}

export function toPinFeatures(points: IncidentMapPoint[], selected = false): PinCollection {
  return {
    type: 'FeatureCollection',
    features: points.map((point) => {
      const band = bandKey(point.priorityBand)
      return {
        type: 'Feature',
        geometry: { type: 'Point', coordinates: [point.lon, point.lat] },
        properties: {
          id: point.id,
          band,
          bandRank: BAND_RANK[band],
          icon: pinImageId(point.priorityBand, point.priority, selected),
          sortKey: point.priority ?? -1,
        },
      }
    }),
  }
}

// Circles only for points in view at street level, so a 2000-pin storm doesn't build 2000 polygons.
export function circlesInView(points: IncidentMapPoint[], bounds: Bbox, zoom: number): CircleCollection {
  if (zoom < CIRCLE_MIN_ZOOM) return { type: 'FeatureCollection', features: [] }
  return {
    type: 'FeatureCollection',
    features: points
      .filter((point) => point.radiusM !== null && point.radiusM > 0 && bboxContains(bounds, [point.lon, point.lat]))
      .map((point) => ({
        type: 'Feature',
        geometry: { type: 'Polygon', coordinates: [circlePolygon(point.lon, point.lat, point.radiusM ?? 0)] },
        properties: { id: point.id, band: bandKey(point.priorityBand) },
      })),
  }
}
