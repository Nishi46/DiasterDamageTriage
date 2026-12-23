import { useCallback, useEffect, useRef, useState } from 'react'
import { bboxContains, type Bbox } from '../../../lib/geo'
import type { GpsFix, GpsResultKind, OffReason } from '../state/location'

// Spec requirement 7: high accuracy, a 15 s timeout, no cached fix older than 60 s.
export const GEOLOCATION_OPTIONS: PositionOptions = { enableHighAccuracy: true, timeout: 15_000, maximumAge: 60_000 }
// Design screen 1a: "Place it on a map instead" appears after 5 s of locating.
export const MAP_OFFER_DELAY_MS = 5_000

export type GeoResult =
  | { type: 'fix'; kind: GpsResultKind; fix: GpsFix }
  | { type: 'error'; reason: Exclude<OffReason, 'cancelled'> }

export interface UseGeolocationOptions {
  bbox: Bbox
  goodAccuracyM: number
  onResult: (result: GeoResult) => void
}

const ERROR_REASONS: Record<number, Exclude<OffReason, 'cancelled' | 'unsupported'>> = {
  1: 'denied',
  2: 'unavailable',
  3: 'timeout',
}

export function classifyFix(fix: GpsFix, bbox: Bbox, goodAccuracyM: number): GpsResultKind {
  if (!bboxContains(bbox, fix.point)) return 'outsideTown'
  return fix.accuracyM <= goodAccuracyM ? 'good' : 'poor'
}

export function useGeolocation({ bbox, goodAccuracyM, onResult }: UseGeolocationOptions) {
  const [showMapOffer, setShowMapOffer] = useState(false)
  // Each request gets an id; a result for an older id (cancelled, replaced or unmounted) is dropped.
  const requestId = useRef(0)
  const offerTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const latest = useRef({ bbox, goodAccuracyM, onResult })

  useEffect(() => {
    latest.current = { bbox, goodAccuracyM, onResult }
  })

  const stop = useCallback(() => {
    requestId.current += 1
    clearTimeout(offerTimer.current)
    setShowMapOffer(false)
  }, [])

  useEffect(
    () => () => {
      requestId.current += 1
      clearTimeout(offerTimer.current)
    },
    [],
  )

  const request = useCallback(() => {
    stop()
    const id = requestId.current
    const geolocation = typeof navigator !== 'undefined' ? navigator.geolocation : undefined
    if (!geolocation) {
      latest.current.onResult({ type: 'error', reason: 'unsupported' })
      return
    }
    offerTimer.current = setTimeout(() => {
      if (id === requestId.current) setShowMapOffer(true)
    }, MAP_OFFER_DELAY_MS)

    const finish = (result: GeoResult) => {
      if (id !== requestId.current) return
      stop()
      latest.current.onResult(result)
    }
    geolocation.getCurrentPosition(
      (position) => {
        const fix: GpsFix = {
          point: [position.coords.longitude, position.coords.latitude],
          accuracyM: position.coords.accuracy,
        }
        const { bbox: box, goodAccuracyM: good } = latest.current
        finish({ type: 'fix', kind: classifyFix(fix, box, good), fix })
      },
      (error) => finish({ type: 'error', reason: ERROR_REASONS[error.code] ?? 'unavailable' }),
      GEOLOCATION_OPTIONS,
    )
  }, [stop])

  return { request, cancel: stop, showMapOffer }
}
