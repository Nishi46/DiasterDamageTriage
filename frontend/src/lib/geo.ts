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
