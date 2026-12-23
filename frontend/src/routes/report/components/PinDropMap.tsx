import 'maplibre-gl/dist/maplibre-gl.css'
import { Map as MapLibreMap, NavigationControl, type MapOptions } from 'maplibre-gl'
import { MapPinOff } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import pinUrl from '../../../assets/pin.svg'
import { useReducedMotion } from '../../../hooks/useReducedMotion'
import { bboxToMaxBounds, type Bbox, type LngLat } from '../../../lib/geo'
import { OPENFREEMAP_STYLE_URL, PIN_MAP_START_ZOOM } from '../../../lib/map/constants'
import styles from './PinDropMap.module.css'

export const PIN_MAP_LABEL = 'Map. Use arrow keys to move the map under the pin.'
// A move that changes the centre by less than this (degrees, about 1 cm) is a zoom in place, not a new spot.
const SAME_POINT_EPSILON = 1e-7

export interface PinDropMapProps {
  // Where the map opens. It's never reported as a location; only moves the resident makes are.
  center: LngLat
  bbox: Bbox
  onUserMove: (point: LngLat) => void
}

type MapStatus = 'loading' | 'ready' | 'error'

// The pin is fixed at the centre and the map moves under it (design screen 1a). Lazy-loaded: MapLibre is large and
// most residents with a good fix never open the map.
export default function PinDropMap({ center, bbox, onUserMove }: PinDropMapProps) {
  const container = useRef<HTMLDivElement>(null)
  const [status, setStatus] = useState<MapStatus>('loading')
  const [announcement, setAnnouncement] = useState('')
  const reducedMotion = useReducedMotion()
  const onMove = useRef(onUserMove)
  // The map is built once per mount; a new opening remounts it (the parent keys it by map session).
  const initial = useRef({ center, bbox, reducedMotion })

  useEffect(() => {
    onMove.current = onUserMove
  })

  useEffect(() => {
    const element = container.current
    if (!element) return
    const { center: start, bbox: box, reducedMotion: reduce } = initial.current
    const options: MapOptions = {
      container: element,
      style: OPENFREEMAP_STYLE_URL,
      center: start,
      zoom: PIN_MAP_START_ZOOM,
      maxBounds: bboxToMaxBounds(box),
      // One finger scrolls the page; two fingers move the map, so the page scroll isn't trapped.
      cooperativeGestures: true,
      keyboard: true,
      dragRotate: false,
      pitchWithRotate: false,
      // MapLibre already skips camera animations under prefers-reduced-motion; this turns off label fades too.
      ...(reduce ? { fadeDuration: 0 } : {}),
    }
    const map = new MapLibreMap(options)
    map.addControl(new NavigationControl({ showCompass: false }), 'bottom-left')

    const canvas = map.getCanvas()
    canvas.setAttribute('role', 'application')
    canvas.setAttribute('aria-label', PIN_MAP_LABEL)

    let last: LngLat = start
    let announced = false
    map.on('load', () => setStatus((current) => (current === 'error' ? current : 'ready')))
    map.on('error', () => setStatus('error'))
    map.on('moveend', (event: { originalEvent?: unknown }) => {
      // Programmatic jumps and the maxBounds clamp have no originalEvent; only the resident's moves count.
      if (!event.originalEvent) return
      const { lng, lat } = map.getCenter()
      if (Math.abs(lng - last[0]) < SAME_POINT_EPSILON && Math.abs(lat - last[1]) < SAME_POINT_EPSILON) return
      last = [lng, lat]
      onMove.current([lng, lat])
      if (!announced) {
        announced = true
        setAnnouncement('Pin placed')
      }
    })

    return () => map.remove()
  }, [])

  return (
    <div className={styles.wrapper}>
      <div className={styles.frame}>
        <div ref={container} className={styles.map} />
        {status !== 'error' && <img src={pinUrl} alt="" className={styles.pin} aria-hidden="true" />}
        {status === 'loading' && <p className={styles.overlay}>Loading map…</p>}
        {status === 'error' && (
          <p className={`${styles.overlay} ${styles.failed}`}>
            <MapPinOff className={styles.icon} aria-hidden="true" focusable="false" />
            Map unavailable. Describe where it is in your text.
          </p>
        )}
      </div>
      <p className={styles.help}>Move the map so the pin sits on the damage. Use two fingers to move it.</p>
      <p className="visually-hidden" role="status" aria-live="polite">
        {announcement}
      </p>
    </div>
  )
}
