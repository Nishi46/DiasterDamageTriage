import { vi } from 'vitest'
import type { Bbox } from '../lib/geo'
import type { MapView, MapViewEvents, MapViewFactory, MapViewport } from '../components/map/mapView'

// A MapView with spies and a way to fire its events, for jsdom (no WebGL).
export interface FakeMapView extends MapView {
  emit<E extends keyof MapViewEvents>(event: E, ...args: Parameters<MapViewEvents[E]>): void
  viewport: MapViewport
}

export function createFakeMapView(viewport: MapViewport = { bounds: [-122, 37, -121, 38] as Bbox, zoom: 12 }) {
  const handlers = new Map<keyof MapViewEvents, Set<(...args: unknown[]) => void>>()
  const view: FakeMapView = {
    viewport,
    setIncidents: vi.fn(),
    setCircles: vi.fn(),
    select: vi.fn(),
    easeTo: vi.fn(),
    jumpTo: vi.fn(),
    fitBounds: vi.fn(),
    setPadding: vi.fn(),
    getViewport: vi.fn(() => view.viewport),
    on: vi.fn((event, handler) => {
      const set = handlers.get(event) ?? new Set()
      set.add(handler as (...args: unknown[]) => void)
      handlers.set(event, set)
      return () => set.delete(handler as (...args: unknown[]) => void)
    }) as MapView['on'],
    destroy: vi.fn(),
    emit: (event, ...args) => handlers.get(event)?.forEach((handler) => handler(...args)),
  }
  return view
}

export function fakeFactory(view: FakeMapView) {
  return vi.fn<MapViewFactory>(async () => view)
}
