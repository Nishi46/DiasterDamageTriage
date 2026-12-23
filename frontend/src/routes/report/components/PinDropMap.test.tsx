import { act, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Bbox, LngLat } from '../../../lib/geo'
import { installMatchMedia } from '../../../test/matchMedia'
import PinDropMap, { PIN_MAP_LABEL } from './PinDropMap'

// MapLibre needs WebGL, which jsdom lacks. This double records options and lets tests fire map events.
const mapState = vi.hoisted(() => ({
  instances: [] as Array<{
    options: Record<string, unknown>
    handlers: Record<string, Array<(event: unknown) => void>>
    center: { lng: number; lat: number }
    canvas: HTMLCanvasElement
    removed: boolean
    controls: unknown[]
  }>,
}))

vi.mock('maplibre-gl', () => {
  class FakeMap {
    state: (typeof mapState.instances)[number]
    constructor(options: Record<string, unknown>) {
      const [lng, lat] = options.center as [number, number]
      this.state = { options, handlers: {}, center: { lng, lat }, canvas: document.createElement('canvas'), removed: false, controls: [] }
      mapState.instances.push(this.state)
    }
    on(type: string, handler: (event: unknown) => void) {
      ;(this.state.handlers[type] ??= []).push(handler)
      return this
    }
    addControl(control: unknown) {
      this.state.controls.push(control)
      return this
    }
    getCenter() {
      return this.state.center
    }
    getCanvas() {
      return this.state.canvas
    }
    remove() {
      this.state.removed = true
    }
  }
  class NavigationControl {
    options: unknown
    constructor(options: unknown) {
      this.options = options
    }
  }
  return { Map: FakeMap, NavigationControl }
})

const BBOX: Bbox = [-121.95, 37.61, -121.8, 37.71]
const CENTER: LngLat = [-121.8747, 37.6624]

function map() {
  const instance = mapState.instances[mapState.instances.length - 1]
  if (!instance) throw new Error('no map')
  return instance
}

function fire(type: string, event: unknown = {}) {
  act(() => map().handlers[type]?.forEach((handler) => handler(event)))
}

function moveTo(lng: number, lat: number, user: boolean) {
  map().center = { lng, lat }
  fire('moveend', user ? { originalEvent: new MouseEvent('mouseup') } : {})
}

beforeEach(() => {
  mapState.instances = []
  installMatchMedia(false)
})

describe('PinDropMap', () => {
  it('opens at the given centre with maxBounds = town box, zoom 16, cooperative gestures and the keyboard on', () => {
    render(<PinDropMap center={CENTER} bbox={BBOX} onUserMove={vi.fn()} />)
    expect(map().options).toMatchObject({
      center: CENTER,
      zoom: 16,
      maxBounds: [
        [-121.95, 37.61],
        [-121.8, 37.71],
      ],
      cooperativeGestures: true,
      keyboard: true,
      style: 'https://tiles.openfreemap.org/styles/positron',
    })
    expect(map().controls).toHaveLength(1)
  })

  it("labels the map as an application with the design's text", () => {
    render(<PinDropMap center={CENTER} bbox={BBOX} onUserMove={vi.fn()} />)
    expect(map().canvas).toHaveAttribute('role', 'application')
    expect(map().canvas).toHaveAttribute('aria-label', PIN_MAP_LABEL)
  })

  it('shows "Loading map…" until the style loads', () => {
    render(<PinDropMap center={CENTER} bbox={BBOX} onUserMove={vi.fn()} />)
    expect(screen.getByText('Loading map…')).toBeInTheDocument()
    fire('load')
    expect(screen.queryByText('Loading map…')).not.toBeInTheDocument()
  })

  it('opening the map reports nothing: the start point is never a move', () => {
    const onUserMove = vi.fn()
    render(<PinDropMap center={CENTER} bbox={BBOX} onUserMove={onUserMove} />)
    fire('load')
    expect(onUserMove).not.toHaveBeenCalled()
  })

  it('a programmatic moveend (no originalEvent, for example the maxBounds clamp) does not call onUserMove', () => {
    const onUserMove = vi.fn()
    render(<PinDropMap center={CENTER} bbox={BBOX} onUserMove={onUserMove} />)
    moveTo(-121.86, 37.67, false)
    expect(onUserMove).not.toHaveBeenCalled()
  })

  it("the resident's moveend calls onUserMove with the new centre", () => {
    const onUserMove = vi.fn()
    render(<PinDropMap center={CENTER} bbox={BBOX} onUserMove={onUserMove} />)
    moveTo(-121.86, 37.67, true)
    expect(onUserMove).toHaveBeenCalledWith([-121.86, 37.67])
  })

  it('a zoom that leaves the centre where it was is not a move (the town centre is never sent)', () => {
    const onUserMove = vi.fn()
    render(<PinDropMap center={CENTER} bbox={BBOX} onUserMove={onUserMove} />)
    moveTo(CENTER[0], CENTER[1], true)
    expect(onUserMove).not.toHaveBeenCalled()
  })

  it('announces "Pin placed" on the first move only', () => {
    render(<PinDropMap center={CENTER} bbox={BBOX} onUserMove={vi.fn()} />)
    const status = screen.getByRole('status')
    expect(status).toHaveTextContent('')
    moveTo(-121.86, 37.67, true)
    expect(status).toHaveTextContent('Pin placed')
    // Clear it by hand to prove a second move doesn't write it again.
    status.textContent = ''
    moveTo(-121.85, 37.68, true)
    expect(status).toHaveTextContent('')
  })

  it('shows the fallback copy when the map errors (tiles fail)', () => {
    render(<PinDropMap center={CENTER} bbox={BBOX} onUserMove={vi.fn()} />)
    fire('error', { error: new Error('tiles') })
    expect(screen.getByText('Map unavailable. Describe where it is in your text.')).toBeInTheDocument()
    fire('load')
    expect(screen.getByText('Map unavailable. Describe where it is in your text.')).toBeInTheDocument()
  })

  it('turns off fades under reduced motion', () => {
    installMatchMedia(true)
    render(<PinDropMap center={CENTER} bbox={BBOX} onUserMove={vi.fn()} />)
    expect(map().options).toMatchObject({ fadeDuration: 0 })
  })

  it('removes the map on unmount', () => {
    const { unmount } = render(<PinDropMap center={CENTER} bbox={BBOX} onUserMove={vi.fn()} />)
    unmount()
    expect(map().removed).toBe(true)
  })
})
