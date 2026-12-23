import { createContext, useContext, type ReactNode } from 'react'
import type { MapViewFactory } from './mapView'

// MapLibre loads only when a map actually mounts, so even the dispatcher login never downloads it.
const loadMaplibreView: MapViewFactory = async (container, options) => {
  const { createMaplibreMapView } = await import('./maplibreMapView')
  return createMaplibreMapView(container, options)
}

const MapViewFactoryContext = createContext<MapViewFactory>(loadMaplibreView)

// Tests swap in a fake MapView here.
export function MapViewFactoryProvider({ factory, children }: { factory: MapViewFactory; children: ReactNode }) {
  return <MapViewFactoryContext.Provider value={factory}>{children}</MapViewFactoryContext.Provider>
}

// eslint-disable-next-line react-refresh/only-export-components
export function useMapViewFactory(): MapViewFactory {
  return useContext(MapViewFactoryContext)
}
