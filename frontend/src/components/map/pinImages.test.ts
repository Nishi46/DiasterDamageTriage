import { describe, expect, it } from 'vitest'
import { COLOR_TOKEN_FALLBACKS } from '../../styles/tokenColors'
import {
  clusterImageId,
  drawCluster,
  drawPin,
  parseImageId,
  pinImageId,
  readPinColors,
  type PinColors,
} from './pinImages'

const COLORS: PinColors = {
  high: '#b42318',
  medium: '#b25e09',
  low: '#3e6e8e',
  unclassified: '#6b7178',
  onPriority: '#ffffff',
  text: '#1b1f23',
  surface: '#ffffff',
  highBg: '#fdecea',
  mediumBg: '#fff1e0',
  mediumText: '#8a4a07',
  lowBg: '#e8f0f6',
  lowText: '#2f5670',
  sunken: '#efede7',
  textSecondary: '#4a5159',
  danger: '#a41f14',
}

interface Call {
  name: string
  args: unknown[]
}

// Records path and paint calls; property writes (fillStyle, font...) are kept as `set:<prop>` calls.
function recordingContext() {
  const calls: Call[] = []
  const target: Record<string, unknown> = {
    measureText: (text: string) => ({ width: text.length * 7 }),
  }
  const ctx = new Proxy(target, {
    get(obj, prop: string) {
      if (prop in obj) return obj[prop]
      return (...args: unknown[]) => {
        calls.push({ name: prop, args })
      }
    },
    set(_obj, prop: string, value: unknown) {
      calls.push({ name: `set:${prop}`, args: [value] })
      return true
    },
  })
  return { ctx: ctx as unknown as CanvasRenderingContext2D, calls }
}

const names = (calls: Call[]) => calls.map((c) => c.name)

describe('image ids', () => {
  it('names pins by band and number, and parses them back', () => {
    expect(pinImageId('high', 82)).toBe('pin-high-82')
    expect(pinImageId(null, null)).toBe('pin-none')
    expect(pinImageId('low', 5, true)).toBe('pin-low-5-sel')
    expect(parseImageId('pin-high-82')).toEqual({ kind: 'pin', band: 'high', priority: 82, selected: false })
    expect(parseImageId('pin-none-sel')).toEqual({ kind: 'pin', band: 'none', priority: null, selected: true })
    expect(clusterImageId(12, 'medium')).toBe('cluster-12-medium')
    expect(parseImageId('cluster-12-medium')).toEqual({ kind: 'cluster', count: 12, band: 'medium' })
    expect(parseImageId('some-basemap-icon')).toBeNull()
  })
})

describe('drawPin', () => {
  it('draws High as a square', () => {
    const { ctx, calls } = recordingContext()
    drawPin(ctx, { band: 'high', priority: 100, selected: false, pixelRatio: 1, colors: COLORS })
    expect(names(calls)).toContain('rect')
    expect(calls.find((c) => c.name === 'fillText')?.args[0]).toBe('100')
  })

  it('draws Medium as a diamond with four lines', () => {
    const { ctx, calls } = recordingContext()
    drawPin(ctx, { band: 'medium', priority: 55, selected: false, pixelRatio: 1, colors: COLORS })
    expect(names(calls).filter((n) => n === 'lineTo')).toHaveLength(4)
    expect(names(calls)).not.toContain('arc')
  })

  it('draws Low as a circle', () => {
    const { ctx, calls } = recordingContext()
    drawPin(ctx, { band: 'low', priority: 18, selected: false, pixelRatio: 1, colors: COLORS })
    expect(names(calls)).toContain('arc')
    expect(names(calls)).not.toContain('setLineDash')
  })

  it('draws Not ranked as a white circle with a dotted border and "…"', () => {
    const { ctx, calls } = recordingContext()
    drawPin(ctx, { band: 'none', priority: null, selected: false, pixelRatio: 1, colors: COLORS })
    expect(names(calls)).toContain('setLineDash')
    expect(calls.find((c) => c.name === 'fillText')?.args[0]).toBe('…')
    expect(calls.filter((c) => c.name === 'set:fillStyle').map((c) => c.args[0])).toContain(COLORS.surface)
  })

  it.each(['high', 'medium', 'low', 'none'] as const)('always strokes %s with the text colour', (band) => {
    const { ctx, calls } = recordingContext()
    drawPin(ctx, { band, priority: band === 'none' ? null : 50, selected: false, pixelRatio: 1, colors: COLORS })
    expect(names(calls)).toContain('stroke')
    expect(calls.filter((c) => c.name === 'set:strokeStyle').map((c) => c.args[0])).toContain(COLORS.text)
  })
})

describe('drawCluster', () => {
  it('draws the count and the top band word', () => {
    const { ctx, calls } = recordingContext()
    drawCluster(ctx, { count: 12, band: 'high', pixelRatio: 1, colors: COLORS })
    const texts = calls.filter((c) => c.name === 'fillText').map((c) => c.args[0])
    expect(texts).toEqual(['12', 'High'])
  })
})

describe('readPinColors', () => {
  it('reads every pin colour through the colour tokens', () => {
    const fallbacks = new Set<string>(Object.values(COLOR_TOKEN_FALLBACKS))
    const colors = readPinColors()
    expect(colors.sunken).toBe(COLOR_TOKEN_FALLBACKS['--color-surface-sunken'])
    expect(colors.high).toBe(COLOR_TOKEN_FALLBACKS['--color-priority-high'])
    for (const value of Object.values(colors)) expect(fallbacks).toContain(value)
  })
})
