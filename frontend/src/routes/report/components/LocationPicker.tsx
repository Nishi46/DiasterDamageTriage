import { LocateFixed, MapPinOff } from 'lucide-react'
import { Suspense, lazy, useCallback, type Dispatch, type ReactNode } from 'react'
import { Button } from '../../../components/ui/Button'
import { Spinner } from '../../../components/ui/Spinner'
import { StatusLine } from '../../../components/ui/StatusLine'
import type { Bbox, LngLat } from '../../../lib/geo'
import { useGeolocation, type GeoResult } from '../hooks/useGeolocation'
import type { LocationAction, LocationState } from '../state/location'
import styles from './LocationPicker.module.css'

// Kept out of the first paint: MapLibre is several hundred KB.
const PinDropMap = lazy(() => import('./PinDropMap'))

export const LOCATION_FIELD_ID = 'report-location'

export interface LocationPickerProps {
  townName: string
  townBbox: Bbox
  townCenter: LngLat
  goodAccuracyM: number
  state: LocationState
  dispatch: Dispatch<LocationAction>
  hasText: boolean
  hasPhoto: boolean
  // "Describe where it is instead": the parent focuses the text field.
  onDescribeInstead: () => void
  locked?: boolean
}

const metres = (accuracyM: number) => `±${Math.round(accuracyM).toLocaleString('en-US')} m`

export function LocationPicker({
  townName,
  townBbox,
  townCenter,
  goodAccuracyM,
  state,
  dispatch,
  hasText,
  hasPhoto,
  onDescribeInstead,
  locked = false,
}: LocationPickerProps) {
  const onResult = useCallback(
    (result: GeoResult) => {
      if (result.type === 'fix') dispatch({ type: 'gpsResult', kind: result.kind, fix: result.fix })
      else dispatch({ type: 'gpsFailed', reason: result.reason })
    },
    [dispatch],
  )
  const geo = useGeolocation({ bbox: townBbox, goodAccuracyM, onResult })

  const locate = () => {
    dispatch({ type: 'locate' })
    geo.request()
  }
  const placeOnMap = () => {
    geo.cancel()
    dispatch({ type: 'placeOnMap' })
  }
  const describeInstead = () => {
    dispatch({ type: 'skip' })
    onDescribeInstead()
  }
  const onUserMove = useCallback((point: LngLat) => dispatch({ type: 'mapMovedByUser', point }), [dispatch])

  const useMyLocation = (
    <Button variant="secondary" fullWidth icon={LocateFixed} ariaDisabled={locked} onClick={locate}>
      Use my location
    </Button>
  )

  let body: ReactNode
  switch (state.status) {
    case 'idle':
      body = (
        <>
          {useMyLocation}
          <p className={styles.hint}>We only use it for this report.</p>
        </>
      )
      break
    case 'locating':
      body = (
        <div className={styles.locating}>
          <Spinner label="Finding you…" />
          {geo.showMapOffer && (
            <Button variant="text" ariaDisabled={locked} onClick={placeOnMap}>
              Place it on a map instead
            </Button>
          )}
        </div>
      )
      break
    case 'good':
      body = (
        <StatusLine
          tone="success"
          action={
            !state.map && (
              <Button variant="text" ariaDisabled={locked} onClick={() => dispatch({ type: 'adjust' })}>
                Adjust on map
              </Button>
            )
          }
        >
          <span className="tabular-nums">Location added · {state.chosen.kind === 'gps' ? metres(state.chosen.accuracyM) : ''}</span>
        </StatusLine>
      )
      break
    case 'outsideTown':
      body = state.serverRejected ? (
        <StatusLine tone="danger" id={`${LOCATION_FIELD_ID}-error`}>
          That spot is outside {townName}. This prototype only covers {townName}. Move the map to where the damage is.
        </StatusLine>
      ) : (
        <StatusLine tone="warning">
          Your location looks outside {townName}. Move the map to where the damage is.
        </StatusLine>
      )
      break
    case 'poor':
      body = (
        <StatusLine
          tone="warning"
          action={
            <Button variant="text" ariaDisabled={locked} onClick={() => dispatch({ type: 'keepRough' })}>
              Keep rough location
            </Button>
          }
        >
          <span className="tabular-nums">
            Your location is rough ({state.fix ? metres(state.fix.accuracyM) : ''}). Move the map so the pin sits on the
            damage.
          </span>
        </StatusLine>
      )
      break
    case 'off':
      body = (
        <StatusLine
          tone="neutral"
          icon={MapPinOff}
          action={
            <Button variant="text" ariaDisabled={locked} onClick={describeInstead}>
              Can&apos;t place it? Describe where it is instead.
            </Button>
          }
        >
          {state.offReason === 'cancelled'
            ? 'Move the map so the pin sits on the damage.'
            : 'Location is off. Move the map so the pin sits on the damage.'}
        </StatusLine>
      )
      break
    case 'pinSet':
      body = <StatusLine tone="success">Pin placed</StatusLine>
      break
    case 'skipped':
      body = (
        <>
          <StatusLine tone="neutral" icon={MapPinOff}>
            <p className={styles.line}>No location set.</p>
            <p className={styles.line}>
              {hasText || !hasPhoto
                ? "Describe where it is, e.g. 'corner of Elm and 3rd'."
                : 'If your photo saved a location, we may use it. Otherwise, add a description so it can be placed on the map.'}
            </p>
          </StatusLine>
          {useMyLocation}
        </>
      )
      break
  }

  const mapStart = state.map ? (state.map.start === 'townCenter' ? townCenter : state.map.start) : null

  return (
    <div className={[styles.field, locked ? styles.locked : ''].filter(Boolean).join(' ')}>
      <h2 id={LOCATION_FIELD_ID} className={styles.label} tabIndex={-1}>
        Where is it?
      </h2>
      {/* One polite region around the status area, so a change of state is announced even when the line remounts. */}
      <div className={styles.status} aria-live="polite">
        {body}
      </div>
      {state.map && mapStart && (
        <Suspense fallback={<p className={styles.mapLoading}>Loading map…</p>}>
          <PinDropMap key={state.map.session} center={mapStart} bbox={townBbox} onUserMove={onUserMove} />
        </Suspense>
      )}
    </div>
  )
}
