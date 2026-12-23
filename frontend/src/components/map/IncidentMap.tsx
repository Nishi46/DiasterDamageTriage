import { MapPinOff } from 'lucide-react'
import { useEffect, useRef, useState, type Ref } from 'react'
import { bboxContains, type Bbox } from '../../lib/geo'
import type { IncidentMapPoint } from '../../types/incident'
import type { SelectionOrigin } from '../incidents/IncidentList'
import { Spinner } from '../ui/Spinner'
import { circlesInView } from './geo'
import type { MapView } from './mapView'
import { useMapViewFactory } from './MapViewFactoryContext'
import styles from './IncidentMap.module.css'

export interface IncidentMapProps {
  // The town's bbox from /config; the map waits for it.
  bbox: Bbox | null
  status: 'loading' | 'ready' | 'error'
  points: IncidentMapPoint[]
  truncated: boolean
  // The list's total, for the truncated notice (plan: reuse /list's count rather than a field on /map).
  listTotal: number
  selectedId: string | null
  selectionOrigin: SelectionOrigin | null
  onSelect: (id: string) => void
  regionRef?: Ref<HTMLElement>
}

const formatCount = (n: number) => n.toLocaleString('en-US')

export function IncidentMap({
  bbox,
  status,
  points,
  truncated,
  listTotal,
  selectedId,
  selectionOrigin,
  onSelect,
  regionRef,
}: IncidentMapProps) {
  const factory = useMapViewFactory()
  const containerRef = useRef<HTMLDivElement>(null)
  const [view, setView] = useState<MapView | null>(null)
  const [tilesFailed, setTilesFailed] = useState(false)

  // Latest values for the view's event handlers, which are subscribed once.
  const pointsRef = useRef(points)
  const onSelectRef = useRef(onSelect)
  useEffect(() => {
    pointsRef.current = points
    onSelectRef.current = onSelect
  })

  const bboxKey = bbox?.join(',')
  useEffect(() => {
    const container = containerRef.current
    if (!container || !bbox) return
    let cancelled = false
    let created: MapView | null = null
    const unsubscribers: Array<() => void> = []

    void factory(container, { bbox }).then((next) => {
      if (cancelled) {
        next.destroy()
        return
      }
      created = next
      unsubscribers.push(
        next.on('pinClick', (id) => onSelectRef.current(id)),
        next.on('tilesFailed', () => setTilesFailed(true)),
        next.on('moveEnd', () => {
          const { bounds, zoom } = next.getViewport()
          next.setCircles(circlesInView(pointsRef.current, bounds, zoom))
        }),
      )
      setView(next)
    })

    return () => {
      cancelled = true
      unsubscribers.forEach((unsubscribe) => unsubscribe())
      created?.destroy()
      setView(null)
    }
    // Re-create only when the town changes; bboxKey stands for bbox.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [factory, bboxKey])

  useEffect(() => {
    if (!view) return
    view.setIncidents(points)
    const { bounds, zoom } = view.getViewport()
    view.setCircles(circlesInView(points, bounds, zoom))
  }, [view, points])

  useEffect(() => {
    if (!view) return
    view.select(selectedId)
    if (selectionOrigin !== 'list' || selectedId === null) return
    const point = pointsRef.current.find((p) => p.id === selectedId)
    if (point && !bboxContains(view.getViewport().bounds, [point.lon, point.lat])) {
      view.easeTo([point.lon, point.lat])
    }
  }, [view, selectedId, selectionOrigin])

  const showLoading = status === 'loading' || !bbox
  return (
    <section ref={regionRef} aria-label="Incident map" tabIndex={0} className={styles.region}>
      <div ref={containerRef} className={styles.canvas} />
      <div className={styles.notices}>
        {truncated && (
          <p className={styles.notice}>
            {`Showing the top ${formatCount(points.length)} incidents by priority. The list has all ${formatCount(listTotal)}.`}
          </p>
        )}
        {tilesFailed && (
          <p className={styles.notice}>
            <MapPinOff className={styles.noticeIcon} aria-hidden="true" focusable="false" />
            Map tiles unavailable. Locations are still shown.
          </p>
        )}
      </div>
      {showLoading && (
        <div className={styles.loading}>
          <Spinner label="Loading incidents…" />
        </div>
      )}
    </section>
  )
}
