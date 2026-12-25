// [longitude, latitude], the order GeoJSON and MapLibre use.
export type LngLat = [number, number]

// [minLon, minLat, maxLon, maxLat], the order of TOWN_BBOX.
export type Bbox = [number, number, number, number]

// MapLibre's LngLatBoundsLike: [[minLon, minLat], [maxLon, maxLat]].
export type MaxBounds = [LngLat, LngLat]

// Edges count as inside, matching the server's service-area check.
export function bboxContains([minLon, minLat, maxLon, maxLat]: Bbox, [lon, lat]: LngLat): boolean {
  return lon >= minLon && lon <= maxLon && lat >= minLat && lat <= maxLat
}

export function bboxToMaxBounds([minLon, minLat, maxLon, maxLat]: Bbox): MaxBounds {
  return [
    [minLon, minLat],
    [maxLon, maxLat],
  ]
}

export function centerOf([minLon, minLat, maxLon, maxLat]: Bbox): LngLat {
  return [(minLon + maxLon) / 2, (minLat + maxLat) / 2]
}

// Mean Earth radius (IUGG), the same sphere PostGIS uses for geography distances to within a few metres here.
const EARTH_RADIUS_M = 6_371_008.8
const toRadians = (degrees: number) => (degrees * Math.PI) / 180

// Great-circle distance in metres (haversine), for "22 m from the incident centre".
export function distanceM(a: { lat: number; lon: number }, b: { lat: number; lon: number }): number {
  const dLat = toRadians(b.lat - a.lat)
  const dLon = toRadians(b.lon - a.lon)
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(toRadians(a.lat)) * Math.cos(toRadians(b.lat)) * Math.sin(dLon / 2) ** 2
  return 2 * EARTH_RADIUS_M * Math.asin(Math.min(1, Math.sqrt(h)))
}
