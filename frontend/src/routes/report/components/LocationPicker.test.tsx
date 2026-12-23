import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useEffect, useReducer } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Bbox, LngLat } from '../../../lib/geo'
import { initialLocationState, locationReducer, type LocationAction, type LocationState } from '../state/location'
import { LocationPicker } from './LocationPicker'

// The real map is covered in PinDropMap.test.tsx. Here a stand-in shows where it opened and lets the test move it.
vi.mock('./PinDropMap', () => ({
  default: ({ center, onUserMove }: { center: LngLat; onUserMove: (point: LngLat) => void }) => (
    <div data-testid="pin-map" data-center={center.join(',')}>
      <button type="button" onClick={() => onUserMove([-121.86, 37.67])}>
        Move map
      </button>
    </div>
  ),
}))

const BBOX: Bbox = [-121.95, 37.61, -121.8, 37.71]
const CENTER: LngLat = [-121.8747, 37.6624]

type Success = (position: GeolocationPosition) => void
type Failure = (error: GeolocationPositionError) => void
let success: Success = () => undefined
let failure: Failure = () => undefined

// What the harness last rendered, for assertions on the reducer state behind the UI.
const probe: { state: LocationState; dispatch: (action: LocationAction) => void } = {
  state: initialLocationState,
  dispatch: () => undefined,
}

function Harness({ hasText = false, hasPhoto = false, onDescribeInstead = vi.fn() }) {
  const [state, dispatch] = useReducer(locationReducer, initialLocationState)
  useEffect(() => {
    probe.state = state
    probe.dispatch = dispatch
  })
  return (
    <LocationPicker
      townName="Pleasanton"
      townBbox={BBOX}
      townCenter={CENTER}
      goodAccuracyM={100}
      state={state}
      dispatch={dispatch}
      hasText={hasText}
      hasPhoto={hasPhoto}
      onDescribeInstead={onDescribeInstead}
    />
  )
}

const fix = (lon: number, lat: number, accuracy: number) =>
  act(() => success({ coords: { longitude: lon, latitude: lat, accuracy } } as GeolocationPosition))
const fail = (code: number) => act(() => failure({ code } as GeolocationPositionError))
const locate = () => userEvent.click(screen.getByRole('button', { name: 'Use my location' }))

beforeEach(() => {
  vi.stubGlobal('navigator', {
    ...navigator,
    geolocation: {
      getCurrentPosition: (ok: Success, bad: Failure) => {
        success = ok
        failure = bad
      },
    },
  })
})

describe('LocationPicker', () => {
  it('idle: "Use my location" and the hint', () => {
    render(<Harness />)
    expect(screen.getByRole('heading', { name: 'Where is it?' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Use my location' })).toBeInTheDocument()
    expect(screen.getByText('We only use it for this report.')).toBeInTheDocument()
  })

  it('locating: "Finding you…", then the map offer after 5 s opens the map at the town centre', async () => {
    render(<Harness />)
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      await locate()
      expect(screen.getByText('Finding you…')).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'Place it on a map instead' })).not.toBeInTheDocument()
      act(() => vi.advanceTimersByTime(5000))
      await userEvent.click(screen.getByRole('button', { name: 'Place it on a map instead' }))
    } finally {
      vi.useRealTimers()
    }
    expect(await screen.findByTestId('pin-map')).toHaveAttribute('data-center', CENTER.join(','))
    expect(screen.getByText('Move the map so the pin sits on the damage.')).toBeInTheDocument()
    expect(probe.state.chosen).toEqual({ kind: 'none' })
  })

  it('good: "Location added · ±12 m" and "Adjust on map" opens at the fix without changing the location', async () => {
    render(<Harness />)
    await locate()
    fix(-121.87, 37.66, 12.4)
    expect(screen.getByText('Location added · ±12 m')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Adjust on map' }))
    expect(await screen.findByTestId('pin-map')).toHaveAttribute('data-center', '-121.87,37.66')
    expect(probe.state.chosen).toEqual({ kind: 'gps', point: [-121.87, 37.66], accuracyM: 12.4 })
  })

  it('outside town: the warning names the town, the map opens at the centre, nothing chosen', async () => {
    render(<Harness />)
    await locate()
    fix(-122.4, 37.77, 10)
    expect(screen.getByText('Your location looks outside Pleasanton. Move the map to where the damage is.')).toBeInTheDocument()
    expect(await screen.findByTestId('pin-map')).toHaveAttribute('data-center', CENTER.join(','))
    expect(probe.state.chosen).toEqual({ kind: 'none' })
  })

  it('poor: rough copy with the accuracy; "Keep rough location" closes the map and keeps the fix', async () => {
    render(<Harness />)
    await locate()
    fix(-121.88, 37.65, 240)
    expect(screen.getByText('Your location is rough (±240 m). Move the map so the pin sits on the damage.')).toBeInTheDocument()
    expect(await screen.findByTestId('pin-map')).toBeInTheDocument()
    expect(probe.state.chosen).toMatchObject({ kind: 'gps', accuracyM: 240 })
    await userEvent.click(screen.getByRole('button', { name: 'Keep rough location' }))
    expect(screen.queryByTestId('pin-map')).not.toBeInTheDocument()
    expect(probe.state.chosen).toMatchObject({ kind: 'gps', accuracyM: 240 })
  })

  it('off: opening the map leaves the location unset; a user move → "Pin placed" and manual', async () => {
    render(<Harness />)
    await locate()
    fail(1)
    expect(screen.getByText('Location is off. Move the map so the pin sits on the damage.')).toBeInTheDocument()
    expect(await screen.findByTestId('pin-map')).toBeInTheDocument()
    expect(probe.state.chosen).toEqual({ kind: 'none' })

    await userEvent.click(screen.getByRole('button', { name: 'Move map' }))
    expect(screen.getByText('Pin placed')).toBeInTheDocument()
    expect(probe.state.chosen).toEqual({ kind: 'manual', point: [-121.86, 37.67] })
  })

  it('"Describe instead" closes the map, skips and asks the parent to focus the text field', async () => {
    const onDescribeInstead = vi.fn()
    render(<Harness hasText onDescribeInstead={onDescribeInstead} />)
    await locate()
    fail(3)
    await userEvent.click(screen.getByRole('button', { name: "Can't place it? Describe where it is instead." }))
    expect(onDescribeInstead).toHaveBeenCalled()
    expect(screen.queryByTestId('pin-map')).not.toBeInTheDocument()
    expect(screen.getByText('No location set.')).toBeInTheDocument()
    expect(screen.getByText("Describe where it is, e.g. 'corner of Elm and 3rd'.")).toBeInTheDocument()
  })

  it('skipped with a photo only: the photo-location hint', async () => {
    render(<Harness hasPhoto />)
    await locate()
    fail(2)
    await userEvent.click(screen.getByRole('button', { name: "Can't place it? Describe where it is instead." }))
    expect(
      screen.getByText('If your photo saved a location, we may use it. Otherwise, add a description so it can be placed on the map.'),
    ).toBeInTheDocument()
  })

  it("the server's outside-area error reopens the map at the town centre with the danger copy", async () => {
    render(<Harness />)
    await locate()
    fix(-121.87, 37.66, 12)
    act(() => probe.dispatch({ type: 'serverOutsideArea' }))
    expect(
      screen.getByText('That spot is outside Pleasanton. This prototype only covers Pleasanton. Move the map to where the damage is.'),
    ).toBeInTheDocument()
    expect(await screen.findByTestId('pin-map')).toHaveAttribute('data-center', CENTER.join(','))
    expect(probe.state.chosen).toEqual({ kind: 'none' })
  })
})
