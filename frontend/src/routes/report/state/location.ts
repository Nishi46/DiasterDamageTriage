import type { LngLat } from '../../../lib/geo'

// The location section's state machine (design screen 1a). The three map rules live here, not in the map:
// 1. opening the map never changes `chosen`;
// 2. only a move the resident makes switches to `manual`;
// 3. an unmoved map leaves the earlier `chosen` in place. The town centre is never a `chosen` value.

export interface GpsFix {
  point: LngLat
  accuracyM: number
}

export type ChosenLocation =
  | { kind: 'none' }
  | { kind: 'gps'; point: LngLat; accuracyM: number }
  | { kind: 'manual'; point: LngLat }

export type LocationStatus = 'idle' | 'locating' | 'good' | 'outsideTown' | 'poor' | 'off' | 'pinSet' | 'skipped'

// 'cancelled' is "Place it on a map instead" while locating.
export type OffReason = 'denied' | 'unavailable' | 'timeout' | 'unsupported' | 'cancelled'

export interface MapView {
  // Where the map opens. 'townCenter' is resolved by the component from the config and never becomes `chosen`.
  start: LngLat | 'townCenter'
  // Changes each time the map is opened afresh, so the component can remount it at the new start.
  session: number
}

export interface LocationState {
  status: LocationStatus
  chosen: ChosenLocation
  map: MapView | null
  fix: GpsFix | null
  offReason: OffReason | null
  // True after the server answered 422 OUTSIDE_SERVICE_AREA, until the resident moves the map.
  serverRejected: boolean
  nextSession: number
}

export type GpsResultKind = 'good' | 'poor' | 'outsideTown'

export type LocationAction =
  | { type: 'locate' }
  | { type: 'gpsResult'; kind: GpsResultKind; fix: GpsFix }
  | { type: 'gpsFailed'; reason: Exclude<OffReason, 'cancelled'> }
  | { type: 'placeOnMap' }
  | { type: 'adjust' }
  | { type: 'mapMovedByUser'; point: LngLat }
  | { type: 'keepRough' }
  | { type: 'skip' }
  | { type: 'serverOutsideArea' }
  | { type: 'reset' }

export const initialLocationState: LocationState = {
  status: 'idle',
  chosen: { kind: 'none' },
  map: null,
  fix: null,
  offReason: null,
  serverRejected: false,
  nextSession: 1,
}

const NONE: ChosenLocation = { kind: 'none' }

function openMap(state: LocationState, start: MapView['start']): Pick<LocationState, 'map' | 'nextSession'> {
  return { map: { start, session: state.nextSession }, nextSession: state.nextSession + 1 }
}

function gpsChoice(fix: GpsFix): ChosenLocation {
  return { kind: 'gps', point: fix.point, accuracyM: fix.accuracyM }
}

export function locationReducer(state: LocationState, action: LocationAction): LocationState {
  switch (action.type) {
    case 'locate':
      return { ...state, status: 'locating', chosen: NONE, map: null, fix: null, offReason: null, serverRejected: false }

    case 'gpsResult': {
      const base = { ...state, fix: action.fix, offReason: null, serverRejected: false }
      if (action.kind === 'good') return { ...base, status: 'good', chosen: gpsChoice(action.fix), map: null }
      if (action.kind === 'poor') {
        return { ...base, status: 'poor', chosen: gpsChoice(action.fix), ...openMap(state, action.fix.point) }
      }
      return { ...base, status: 'outsideTown', chosen: NONE, ...openMap(state, 'townCenter') }
    }

    case 'gpsFailed':
      return { ...state, status: 'off', offReason: action.reason, chosen: NONE, fix: null, ...openMap(state, 'townCenter') }

    case 'placeOnMap':
      return { ...state, status: 'off', offReason: 'cancelled', chosen: NONE, fix: null, ...openMap(state, 'townCenter') }

    case 'adjust':
      if (state.status !== 'good' || !state.fix || state.map) return state
      return { ...state, ...openMap(state, state.fix.point) }

    case 'mapMovedByUser':
      if (!state.map) return state
      return { ...state, status: 'pinSet', chosen: { kind: 'manual', point: action.point }, serverRejected: false }

    case 'keepRough':
      if (state.status !== 'poor' || !state.fix) return state
      return { ...state, status: 'good', chosen: gpsChoice(state.fix), map: null }

    case 'skip':
      return { ...state, status: 'skipped', chosen: NONE, map: null, serverRejected: false }

    case 'serverOutsideArea':
      return { ...state, status: 'outsideTown', chosen: NONE, serverRejected: true, ...openMap(state, 'townCenter') }

    case 'reset':
      return initialLocationState
  }
}
