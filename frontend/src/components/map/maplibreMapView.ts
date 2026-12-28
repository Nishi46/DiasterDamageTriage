import 'maplibre-gl/dist/maplibre-gl.css'
import {
  GeoJSONSource,
  Map as MapLibreMap,
  NavigationControl,
  setWorkerUrl,
  type MapGeoJSONFeature,
  type PointLike,
} from 'maplibre-gl'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url'
import { OPENFREEMAP_STYLE_URL } from '../../lib/map/constants'
import type { Bbox, LngLat } from '../../lib/geo'
import { BAND_RANK } from '../../lib/priority'
import type { IncidentMapPoint } from '../../types/incident'
import { toPinFeatures, type CircleCollection } from './geo'
import { loadStyle } from './loadStyle'
import type { MapPadding, MapView, MapViewEvents, MapViewFactory, MapViewOptions } from './mapView'
import { readPinColors, renderImage } from './pinImages'

// MapLibre 6 finds its worker next to its own file (new URL('maplibre-gl-worker.mjs', import.meta.url)). Vite's dev
// pre-bundling and its production build both move that file without the worker (a 504 in dev, a missing file in dist),
// so the map stayed blank. Pointing at the worker through a ?url import works in both. The worker has no imports.
setWorkerUrl(workerUrl)

// Checked by hand (plan M1–M6): jsdom has no WebGL, so components are tested against a fake MapView instead.

const SOURCE_PINS = 'dt-incidents'
const SOURCE_CIRCLES = 'dt-circles'
const SOURCE_SELECTED = 'dt-selected'
const LAYER_CIRCLE_FILL = 'dt-circles-fill'
const LAYER_CIRCLE_LINE = 'dt-circles-line'
const LAYER_CLUSTERS = 'dt-clusters'
const LAYER_PINS = 'dt-pins'
const LAYER_SELECTED = 'dt-selected'
const OUR_SOURCES = new Set([SOURCE_PINS, SOURCE_CIRCLES, SOURCE_SELECTED])

const CLUSTER_MAX_ZOOM = 14
const CLUSTER_RADIUS = 50
// --tap-min: a 44 × 44 px box around the tap, so a 28 px pin is easy to hit.
const HIT_BOX_HALF = 22
// --duration-pan
const PAN_MS = 300
const UNCERTAINTY_OPACITY = 0.15
const FIT_PADDING = 24

const EMPTY = { type: 'FeatureCollection' as const, features: [] }

function bandColorExpression() {
  const colors = readPinColors()
  return ['match', ['get', 'band'], 'high', colors.high, 'medium', colors.medium, 'low', colors.low, colors.unclassified]
}

function toBbox(map: MapLibreMap): Bbox {
  const bounds = map.getBounds()
  return [bounds.getWest(), bounds.getSouth(), bounds.getEast(), bounds.getNorth()]
}

function prefersReducedMotion(): boolean {
  return typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

class MaplibreMapView implements MapView {
  private readonly map: MapLibreMap
  private readonly handlers: { [E in keyof MapViewEvents]: Set<MapViewEvents[E]> } = {
    pinClick: new Set(),
    moveEnd: new Set(),
    tilesFailed: new Set(),
    ready: new Set(),
  }
  private loaded = false
  private tilesFailedSent = false
  private points: IncidentMapPoint[] = []
  private circles: CircleCollection = EMPTY
  private selectedId: string | null = null

  constructor(container: HTMLElement, options: MapViewOptions, style: Awaited<ReturnType<typeof loadStyle>>) {
    const [minLon, minLat, maxLon, maxLat] = options.bbox
    this.map = new MapLibreMap({
      container,
      style: style.style,
      bounds: [minLon, minLat, maxLon, maxLat],
      fitBoundsOptions: { padding: FIT_PADDING },
      attributionControl: { compact: false },
    })
    this.map.addControl(new NavigationControl({ showCompass: false }), 'top-right')

    // Pins and clusters are drawn on first use. MapLibre 6 only uses an image supplied by this resolver: the
    // styleimagemissing event now fires after the request has failed, so drawing there left the map without pins.
    this.map.setMissingStyleImageResolver((id) => {
      const pixelRatio = window.devicePixelRatio || 1
      const image = renderImage(id, pixelRatio)
      if (image && !this.map.hasImage(id)) this.map.addImage(id, image, { pixelRatio })
    })
    this.map.on('load', () => {
      this.addLayers()
      this.loaded = true
      this.flush()
      this.emit('ready')
      if (!style.tilesAvailable) this.failTiles()
    })
    this.map.on('error', (event) => {
      const sourceId = (event as { sourceId?: unknown }).sourceId
      if (typeof sourceId === 'string' && !OUR_SOURCES.has(sourceId)) this.failTiles()
    })
    this.map.on('moveend', () => this.emit('moveEnd'))
    this.map.on('click', (event) => this.handleClick(event.point))
  }

  private addLayers() {
    const map = this.map
    map.addSource(SOURCE_CIRCLES, { type: 'geojson', data: EMPTY })
    map.addSource(SOURCE_PINS, {
      type: 'geojson',
      data: EMPTY,
      cluster: true,
      clusterMaxZoom: CLUSTER_MAX_ZOOM,
      clusterRadius: CLUSTER_RADIUS,
      clusterProperties: { maxRank: ['max', ['get', 'bandRank']] },
    })
    map.addSource(SOURCE_SELECTED, { type: 'geojson', data: EMPTY })

    map.addLayer({
      id: LAYER_CIRCLE_FILL,
      type: 'fill',
      source: SOURCE_CIRCLES,
      paint: { 'fill-color': bandColorExpression() as never, 'fill-opacity': UNCERTAINTY_OPACITY },
    })
    map.addLayer({
      id: LAYER_CIRCLE_LINE,
      type: 'line',
      source: SOURCE_CIRCLES,
      paint: { 'line-color': bandColorExpression() as never, 'line-width': 1 },
    })
    map.addLayer({
      id: LAYER_CLUSTERS,
      type: 'symbol',
      source: SOURCE_PINS,
      filter: ['has', 'point_count'],
      layout: {
        'icon-image': [
          'concat',
          'cluster-',
          ['to-string', ['get', 'point_count']],
          '-',
          [
            'match',
            ['get', 'maxRank'],
            BAND_RANK.high,
            'high',
            BAND_RANK.medium,
            'medium',
            BAND_RANK.low,
            'low',
            'none',
          ],
        ],
        'icon-allow-overlap': true,
        'icon-ignore-placement': true,
      },
    })
    map.addLayer({
      id: LAYER_PINS,
      type: 'symbol',
      source: SOURCE_PINS,
      filter: ['!', ['has', 'point_count']],
      layout: {
        'icon-image': ['get', 'icon'],
        'icon-allow-overlap': true,
        'icon-ignore-placement': true,
        'symbol-sort-key': ['get', 'sortKey'],
      },
    })
    // Its own unclustered source, so the selected pin stays visible on top even inside a cluster.
    map.addLayer({
      id: LAYER_SELECTED,
      type: 'symbol',
      source: SOURCE_SELECTED,
      layout: { 'icon-image': ['get', 'icon'], 'icon-allow-overlap': true, 'icon-ignore-placement': true },
    })
  }

  private flush() {
    if (!this.loaded) return
    this.source(SOURCE_PINS)?.setData(toPinFeatures(this.points))
    this.source(SOURCE_CIRCLES)?.setData(this.circles)
    const selected = this.points.filter((point) => point.id === this.selectedId)
    this.source(SOURCE_SELECTED)?.setData(toPinFeatures(selected, true))
  }

  private source(id: string): GeoJSONSource | undefined {
    const source = this.map.getSource(id)
    return source instanceof GeoJSONSource ? source : undefined
  }

  private failTiles() {
    if (this.tilesFailedSent) return
    this.tilesFailedSent = true
    this.emit('tilesFailed')
  }

  private handleClick(point: { x: number; y: number }) {
    const box: [PointLike, PointLike] = [
      [point.x - HIT_BOX_HALF, point.y - HIT_BOX_HALF],
      [point.x + HIT_BOX_HALF, point.y + HIT_BOX_HALF],
    ]
    const features = this.map.queryRenderedFeatures(box, { layers: [LAYER_SELECTED, LAYER_PINS, LAYER_CLUSTERS] })
    const nearest = this.nearest(features, point)
    if (!nearest) return

    const clusterId = nearest.properties?.cluster_id
    if (typeof clusterId === 'number' && nearest.geometry.type === 'Point') {
      const center = nearest.geometry.coordinates as LngLat
      void this.source(SOURCE_PINS)
        ?.getClusterExpansionZoom(clusterId)
        .then((zoom) => this.map.easeTo({ center, zoom, duration: prefersReducedMotion() ? 0 : PAN_MS }))
      return
    }
    const id = nearest.properties?.id
    if (typeof id === 'string') this.emit('pinClick', id)
  }

  private nearest(features: MapGeoJSONFeature[], point: { x: number; y: number }): MapGeoJSONFeature | undefined {
    let best: MapGeoJSONFeature | undefined
    let bestDistance = Infinity
    for (const feature of features) {
      if (feature.geometry.type !== 'Point') continue
      const projected = this.map.project(feature.geometry.coordinates as LngLat)
      const distance = Math.hypot(projected.x - point.x, projected.y - point.y)
      if (distance < bestDistance) {
        best = feature
        bestDistance = distance
      }
    }
    return best
  }

  private emit<E extends keyof MapViewEvents>(event: E, ...args: Parameters<MapViewEvents[E]>) {
    for (const handler of this.handlers[event]) (handler as (...a: Parameters<MapViewEvents[E]>) => void)(...args)
  }

  setIncidents(points: IncidentMapPoint[]) {
    this.points = points
    this.flush()
  }

  setCircles(circles: CircleCollection) {
    this.circles = circles
    this.flush()
  }

  select(id: string | null) {
    this.selectedId = id
    this.flush()
  }

  easeTo(center: LngLat) {
    if (prefersReducedMotion()) this.jumpTo(center)
    else this.map.easeTo({ center, duration: PAN_MS })
  }

  jumpTo(center: LngLat) {
    this.map.jumpTo({ center })
  }

  fitBounds([minLon, minLat, maxLon, maxLat]: Bbox) {
    this.map.fitBounds([minLon, minLat, maxLon, maxLat], { padding: FIT_PADDING, animate: false })
  }

  setPadding(padding: MapPadding) {
    this.map.setPadding(padding)
  }

  getViewport() {
    return { bounds: toBbox(this.map), zoom: this.map.getZoom() }
  }

  on<E extends keyof MapViewEvents>(event: E, handler: MapViewEvents[E]): () => void {
    const set = this.handlers[event] as Set<MapViewEvents[E]>
    set.add(handler)
    return () => set.delete(handler)
  }

  destroy() {
    for (const set of Object.values(this.handlers)) set.clear()
    this.map.remove()
  }
}

export const createMaplibreMapView: MapViewFactory = async (container, options) => {
  const style = await loadStyle(OPENFREEMAP_STYLE_URL)
  return new MaplibreMapView(container, options, style)
}
