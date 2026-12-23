import type { Bbox, LngLat } from '../../lib/geo'
import type { IncidentMapPoint } from '../../types/incident'
import type { CircleCollection } from './geo'

export interface MapViewport {
  bounds: Bbox
  zoom: number
}

export interface MapPadding {
  top: number
  right: number
  bottom: number
  left: number
}

export interface MapViewEvents {
  // A pin (not a cluster) was clicked or tapped. Clusters zoom in inside the adapter.
  pinClick: (id: string) => void
  // The map stopped moving (pan, zoom, fit).
  moveEnd: () => void
  // The base map style or its tiles couldn't load; pins still draw.
  tilesFailed: () => void
  // The style has loaded and data calls now take effect.
  ready: () => void
}

// Everything the screen needs from a map. MapLibre lives behind this (maplibreMapView.ts), so components are
// tested in jsdom, which has no WebGL, against a fake.
export interface MapView {
  // Replaces the pin data in place (MapLibre `setData`); never rebuilds the map.
  setIncidents(points: IncidentMapPoint[]): void
  setCircles(circles: CircleCollection): void
  // Draws the selected pin large and on top; null clears it.
  select(id: string | null): void
  easeTo(center: LngLat): void
  jumpTo(center: LngLat): void
  fitBounds(bbox: Bbox): void
  setPadding(padding: MapPadding): void
  getViewport(): MapViewport
  on<E extends keyof MapViewEvents>(event: E, handler: MapViewEvents[E]): () => void
  destroy(): void
}

export interface MapViewOptions {
  // The town's bounding box: the first view, before any data arrives.
  bbox: Bbox
}

// Async so the real factory can load MapLibre (about 800 KB) only when a map mounts.
export type MapViewFactory = (container: HTMLElement, options: MapViewOptions) => Promise<MapView>
