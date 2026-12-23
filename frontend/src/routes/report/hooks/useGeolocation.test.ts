import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Bbox } from '../../../lib/geo'
import { GEOLOCATION_OPTIONS, MAP_OFFER_DELAY_MS, useGeolocation, type GeoResult } from './useGeolocation'

const BBOX: Bbox = [-121.95, 37.61, -121.8, 37.71]

type Success = (position: GeolocationPosition) => void
type Failure = (error: GeolocationPositionError) => void

let success: Success | undefined
let failure: Failure | undefined
let getCurrentPosition: ReturnType<typeof vi.fn>

function position(lon: number, lat: number, accuracy: number): GeolocationPosition {
  return { coords: { longitude: lon, latitude: lat, accuracy } } as GeolocationPosition
}

function positionError(code: number): GeolocationPositionError {
  return { code, message: '', PERMISSION_DENIED: 1, POSITION_UNAVAILABLE: 2, TIMEOUT: 3 } as GeolocationPositionError
}

function setup() {
  const onResult = vi.fn<(result: GeoResult) => void>()
  const hook = renderHook(() => useGeolocation({ bbox: BBOX, goodAccuracyM: 100, onResult }))
  return { onResult, hook }
}

beforeEach(() => {
  vi.useFakeTimers()
  success = undefined
  failure = undefined
  getCurrentPosition = vi.fn((ok: Success, fail: Failure) => {
    success = ok
    failure = fail
  })
  vi.stubGlobal('navigator', { ...navigator, geolocation: { getCurrentPosition } })
})

afterEach(() => {
  vi.useRealTimers()
})

describe('useGeolocation', () => {
  it('asks for a high-accuracy fix with a 15 s timeout and no fix older than 60 s', () => {
    const { hook } = setup()
    act(() => hook.result.current.request())
    expect(getCurrentPosition).toHaveBeenCalledWith(expect.any(Function), expect.any(Function), GEOLOCATION_OPTIONS)
    expect(GEOLOCATION_OPTIONS).toEqual({ enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 })
  })

  it('reports a good fix inside town', () => {
    const { hook, onResult } = setup()
    act(() => hook.result.current.request())
    act(() => success?.(position(-121.87, 37.66, 12)))
    expect(onResult).toHaveBeenCalledWith({ type: 'fix', kind: 'good', fix: { point: [-121.87, 37.66], accuracyM: 12 } })
  })

  it('reports a poor fix (240 m) inside town', () => {
    const { hook, onResult } = setup()
    act(() => hook.result.current.request())
    act(() => success?.(position(-121.87, 37.66, 240)))
    expect(onResult).toHaveBeenCalledWith({ type: 'fix', kind: 'poor', fix: { point: [-121.87, 37.66], accuracyM: 240 } })
  })

  it('reports a fix outside town whatever its accuracy', () => {
    const { hook, onResult } = setup()
    act(() => hook.result.current.request())
    act(() => success?.(position(-122.4, 37.77, 5)))
    expect(onResult).toHaveBeenCalledWith(expect.objectContaining({ type: 'fix', kind: 'outsideTown' }))
  })

  it.each([
    [1, 'denied'],
    [2, 'unavailable'],
    [3, 'timeout'],
  ] as const)('maps error code %i to off (%s)', (code, reason) => {
    const { hook, onResult } = setup()
    act(() => hook.result.current.request())
    act(() => failure?.(positionError(code)))
    expect(onResult).toHaveBeenCalledWith({ type: 'error', reason })
  })

  it('reports unsupported when the browser has no geolocation API', () => {
    vi.stubGlobal('navigator', { ...navigator, geolocation: undefined })
    const { hook, onResult } = setup()
    act(() => hook.result.current.request())
    expect(onResult).toHaveBeenCalledWith({ type: 'error', reason: 'unsupported' })
  })

  it('offers the map after 5 s, and stops offering once a result arrives', () => {
    const { hook } = setup()
    act(() => hook.result.current.request())
    expect(hook.result.current.showMapOffer).toBe(false)
    act(() => vi.advanceTimersByTime(MAP_OFFER_DELAY_MS - 1))
    expect(hook.result.current.showMapOffer).toBe(false)
    act(() => vi.advanceTimersByTime(1))
    expect(hook.result.current.showMapOffer).toBe(true)
    act(() => success?.(position(-121.87, 37.66, 12)))
    expect(hook.result.current.showMapOffer).toBe(false)
  })

  it('ignores a result that arrives after cancel()', () => {
    const { hook, onResult } = setup()
    act(() => hook.result.current.request())
    act(() => hook.result.current.cancel())
    act(() => success?.(position(-121.87, 37.66, 12)))
    act(() => failure?.(positionError(1)))
    expect(onResult).not.toHaveBeenCalled()
    expect(hook.result.current.showMapOffer).toBe(false)
  })

  it('ignores a result that arrives after unmounting', () => {
    const { hook, onResult } = setup()
    act(() => hook.result.current.request())
    hook.unmount()
    success?.(position(-121.87, 37.66, 12))
    expect(onResult).not.toHaveBeenCalled()
  })
})
