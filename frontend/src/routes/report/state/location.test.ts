import { describe, expect, it } from 'vitest'
import type { LngLat } from '../../../lib/geo'
import {
  initialLocationState,
  locationReducer,
  type GpsFix,
  type LocationAction,
  type LocationState,
} from './location'

const FIX: GpsFix = { point: [-121.87, 37.66], accuracyM: 12 }
const ROUGH: GpsFix = { point: [-121.88, 37.65], accuracyM: 240 }
const FAR: GpsFix = { point: [-122.4, 37.77], accuracyM: 20 }
const PIN: LngLat = [-121.86, 37.67]

function run(...actions: LocationAction[]): LocationState {
  return actions.reduce(locationReducer, initialLocationState)
}

describe('locationReducer', () => {
  it('starts idle with nothing chosen and the map closed', () => {
    expect(initialLocationState).toMatchObject({ status: 'idle', chosen: { kind: 'none' }, map: null })
  })

  it('locate moves to locating without choosing anything', () => {
    expect(run({ type: 'locate' })).toMatchObject({ status: 'locating', chosen: { kind: 'none' }, map: null })
  })

  it('a good fix is chosen as GPS with its accuracy and keeps the map closed', () => {
    const state = run({ type: 'locate' }, { type: 'gpsResult', kind: 'good', fix: FIX })
    expect(state.status).toBe('good')
    expect(state.chosen).toEqual({ kind: 'gps', point: FIX.point, accuracyM: 12 })
    expect(state.map).toBeNull()
  })

  describe('opening the map sets no location', () => {
    it('denied: the map opens at the town centre and nothing is chosen', () => {
      const state = run({ type: 'locate' }, { type: 'gpsFailed', reason: 'denied' })
      expect(state.status).toBe('off')
      expect(state.offReason).toBe('denied')
      expect(state.map).toMatchObject({ start: 'townCenter' })
      expect(state.chosen).toEqual({ kind: 'none' })
    })

    it('poor: the map opens at the fix and the GPS point is chosen with its real accuracy', () => {
      const state = run({ type: 'locate' }, { type: 'gpsResult', kind: 'poor', fix: ROUGH })
      expect(state.status).toBe('poor')
      expect(state.map).toMatchObject({ start: ROUGH.point })
      expect(state.chosen).toEqual({ kind: 'gps', point: ROUGH.point, accuracyM: 240 })
    })

    it('outside town: the map opens at the town centre and nothing is chosen', () => {
      const state = run({ type: 'locate' }, { type: 'gpsResult', kind: 'outsideTown', fix: FAR })
      expect(state.status).toBe('outsideTown')
      expect(state.map).toMatchObject({ start: 'townCenter' })
      expect(state.chosen).toEqual({ kind: 'none' })
    })

    it('placing on a map instead while locating opens at the town centre and chooses nothing', () => {
      const state = run({ type: 'locate' }, { type: 'placeOnMap' })
      expect(state.status).toBe('off')
      expect(state.offReason).toBe('cancelled')
      expect(state.map).toMatchObject({ start: 'townCenter' })
      expect(state.chosen).toEqual({ kind: 'none' })
    })

    it('adjust from good keeps the fix until the map is moved', () => {
      const state = run({ type: 'locate' }, { type: 'gpsResult', kind: 'good', fix: FIX }, { type: 'adjust' })
      expect(state.status).toBe('good')
      expect(state.map).toMatchObject({ start: FIX.point })
      expect(state.chosen).toEqual({ kind: 'gps', point: FIX.point, accuracyM: 12 })
    })
  })

  describe('the first move sets manual', () => {
    it('denied, then moved: the pin is chosen as manual', () => {
      const state = run(
        { type: 'locate' },
        { type: 'gpsFailed', reason: 'denied' },
        { type: 'mapMovedByUser', point: PIN },
      )
      expect(state.status).toBe('pinSet')
      expect(state.chosen).toEqual({ kind: 'manual', point: PIN })
      expect(state.map).not.toBeNull()
    })

    it('poor, then moved: manual replaces the rough fix', () => {
      const state = run(
        { type: 'locate' },
        { type: 'gpsResult', kind: 'poor', fix: ROUGH },
        { type: 'mapMovedByUser', point: PIN },
      )
      expect(state.chosen).toEqual({ kind: 'manual', point: PIN })
    })

    it('later moves update the point', () => {
      const next: LngLat = [-121.85, 37.68]
      const state = run(
        { type: 'locate' },
        { type: 'gpsFailed', reason: 'timeout' },
        { type: 'mapMovedByUser', point: PIN },
        { type: 'mapMovedByUser', point: next },
      )
      expect(state.chosen).toEqual({ kind: 'manual', point: next })
    })

    it('a move while the map is closed is ignored', () => {
      const state = run({ type: 'locate' }, { type: 'gpsResult', kind: 'good', fix: FIX }, { type: 'mapMovedByUser', point: PIN })
      expect(state.chosen).toEqual({ kind: 'gps', point: FIX.point, accuracyM: 12 })
    })
  })

  describe('an unmoved map sends the earlier state', () => {
    it('poor → GPS with the real accuracy', () => {
      const state = run({ type: 'locate' }, { type: 'gpsResult', kind: 'poor', fix: ROUGH })
      expect(state.map).not.toBeNull()
      expect(state.chosen).toEqual({ kind: 'gps', point: ROUGH.point, accuracyM: 240 })
    })

    it('denied → none', () => {
      const state = run({ type: 'locate' }, { type: 'gpsFailed', reason: 'unavailable' })
      expect(state.chosen).toEqual({ kind: 'none' })
    })
  })

  it('keepRough closes the map and keeps the fix with its real accuracy', () => {
    const state = run({ type: 'locate' }, { type: 'gpsResult', kind: 'poor', fix: { point: ROUGH.point, accuracyM: 800 } }, { type: 'keepRough' })
    expect(state.map).toBeNull()
    expect(state.status).toBe('good')
    expect(state.chosen).toEqual({ kind: 'gps', point: ROUGH.point, accuracyM: 800 })
  })

  it('skip ("Describe instead") closes the map and chooses nothing, even after a move', () => {
    const state = run(
      { type: 'locate' },
      { type: 'gpsFailed', reason: 'denied' },
      { type: 'mapMovedByUser', point: PIN },
      { type: 'skip' },
    )
    expect(state).toMatchObject({ status: 'skipped', chosen: { kind: 'none' }, map: null })
  })

  it("the server's outside-area error reopens the map at the town centre with nothing chosen", () => {
    const before = run({ type: 'locate' }, { type: 'gpsResult', kind: 'good', fix: FIX })
    const state = locationReducer(before, { type: 'serverOutsideArea' })
    expect(state.status).toBe('outsideTown')
    expect(state.serverRejected).toBe(true)
    expect(state.map).toMatchObject({ start: 'townCenter' })
    expect(state.map?.session).toBeGreaterThan(0)
    expect(state.chosen).toEqual({ kind: 'none' })
  })

  it('each opening of the map gets a new session, so the map starts fresh', () => {
    const first = run({ type: 'locate' }, { type: 'gpsFailed', reason: 'denied' })
    const second = locationReducer(locationReducer(first, { type: 'skip' }), { type: 'locate' })
    const reopened = locationReducer(second, { type: 'gpsFailed', reason: 'denied' })
    expect(reopened.map?.session).not.toBe(first.map?.session)
  })

  it('the town centre is never a chosen value', () => {
    // No action carries the town centre: the map only reports points the resident moved it to.
    const states = [
      run({ type: 'locate' }, { type: 'gpsFailed', reason: 'denied' }),
      run({ type: 'locate' }, { type: 'placeOnMap' }),
      run({ type: 'locate' }, { type: 'gpsResult', kind: 'outsideTown', fix: FAR }),
      locationReducer(run({ type: 'locate' }, { type: 'gpsResult', kind: 'good', fix: FIX }), { type: 'serverOutsideArea' }),
    ]
    for (const state of states) expect(state.chosen).toEqual({ kind: 'none' })
  })

  it('a moved pin after the server error is manual again and clears the rejection', () => {
    const rejected = locationReducer(run({ type: 'locate' }, { type: 'gpsResult', kind: 'good', fix: FIX }), {
      type: 'serverOutsideArea',
    })
    const state = locationReducer(rejected, { type: 'mapMovedByUser', point: PIN })
    expect(state).toMatchObject({ status: 'pinSet', serverRejected: false, chosen: { kind: 'manual', point: PIN } })
  })

  it('reset returns to the initial state', () => {
    expect(run({ type: 'locate' }, { type: 'gpsFailed', reason: 'denied' }, { type: 'reset' })).toEqual(initialLocationState)
  })
})
