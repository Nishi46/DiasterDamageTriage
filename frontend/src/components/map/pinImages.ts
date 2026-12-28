import { BAND_LABEL, type BandKey } from '../../lib/priority'
import { readTokenColor, type ColorToken } from '../../styles/tokenColors'
import type { PriorityBand } from '../../types/incident'

// Pins and clusters are images drawn here, not map text, so their numbers show even when the tile host (and its
// glyphs) is down (spec edge case 11). MapLibre asks for each id through the map's missing-image resolver.

export interface PinColors {
  high: string
  medium: string
  low: string
  unclassified: string
  onPriority: string
  text: string
  surface: string
  highBg: string
  mediumBg: string
  mediumText: string
  lowBg: string
  lowText: string
  sunken: string
  textSecondary: string
  danger: string
}

const PIN_TOKENS: Record<keyof PinColors, ColorToken> = {
  high: '--color-priority-high',
  medium: '--color-priority-medium',
  low: '--color-priority-low',
  unclassified: '--color-unclassified',
  onPriority: '--color-on-priority',
  text: '--color-text',
  surface: '--color-surface',
  highBg: '--color-priority-high-bg',
  mediumBg: '--color-priority-medium-bg',
  mediumText: '--color-priority-medium-text',
  lowBg: '--color-priority-low-bg',
  lowText: '--color-priority-low-text',
  sunken: '--color-surface-sunken',
  textSecondary: '--color-text-secondary',
  danger: '--color-danger',
}

let cachedColors: PinColors | null = null

// Read once from the CSS custom properties, so the pins follow the tokens.
export function readPinColors(): PinColors {
  if (cachedColors) return cachedColors
  const entries = Object.entries(PIN_TOKENS).map(([key, token]) => [key, readTokenColor(token)])
  cachedColors = Object.fromEntries(entries) as PinColors
  return cachedColors
}

// Sizes in CSS pixels (tokens: --pin-size, --pin-size-lg, --outline-selected, --pin-stroke, --border-thick).
const PIN_SIZE = 28
const PIN_SIZE_LG = 36
const OUTLINE_SELECTED = 3
const PIN_STROKE = 1
const BORDER_THICK = 2
const MARGIN = OUTLINE_SELECTED + PIN_STROKE
const FONT = '"Public Sans", system-ui, sans-serif'
const MAX_CLUSTER_LABEL = 999

export type ParsedImageId =
  | { kind: 'pin'; band: BandKey; priority: number | null; selected: boolean }
  | { kind: 'cluster'; count: number; band: BandKey }

export function pinImageId(band: PriorityBand | null, priority: number | null, selected = false): string {
  const base = band === null || priority === null ? 'pin-none' : `pin-${band}-${priority}`
  return selected ? `${base}-sel` : base
}

export function clusterImageId(count: number, band: BandKey): string {
  return `cluster-${count}-${band}`
}

const PIN_ID = /^pin-(?:(none)|(high|medium|low)-(\d{1,3}))(-sel)?$/
const CLUSTER_ID = /^cluster-(\d+)-(high|medium|low|none)$/

// Null for ids that aren't ours (the base map's own sprites).
export function parseImageId(id: string): ParsedImageId | null {
  const pin = PIN_ID.exec(id)
  if (pin) {
    const selected = pin[4] !== undefined
    if (pin[1]) return { kind: 'pin', band: 'none', priority: null, selected }
    return { kind: 'pin', band: pin[2] as PriorityBand, priority: Number(pin[3]), selected }
  }
  const cluster = CLUSTER_ID.exec(id)
  if (cluster) return { kind: 'cluster', count: Number(cluster[1]), band: cluster[2] as BandKey }
  return null
}

export function pinCanvasSize(selected: boolean): number {
  return (selected ? PIN_SIZE_LG : PIN_SIZE) + 2 * MARGIN
}

function shapePath(ctx: CanvasRenderingContext2D, band: BandKey, centre: number, half: number) {
  ctx.beginPath()
  if (band === 'high') {
    ctx.rect(centre - half, centre - half, half * 2, half * 2)
  } else if (band === 'medium') {
    ctx.moveTo(centre, centre - half)
    ctx.lineTo(centre + half, centre)
    ctx.lineTo(centre, centre + half)
    ctx.lineTo(centre - half, centre)
    ctx.lineTo(centre, centre - half)
    ctx.closePath()
  } else {
    ctx.arc(centre, centre, half, 0, Math.PI * 2)
  }
}

export interface DrawPinOptions {
  band: BandKey
  priority: number | null
  selected: boolean
  pixelRatio: number
  colors: PinColors
}

// Square (High), diamond (Medium), circle (Low), white circle with a dotted border (Not ranked); each with a
// 1 px text-coloured outer stroke, so the silhouettes differ even in greyscale (design, Screen F).
export function drawPin(ctx: CanvasRenderingContext2D, { band, priority, selected, pixelRatio, colors }: DrawPinOptions) {
  const size = selected ? PIN_SIZE_LG : PIN_SIZE
  const centre = pinCanvasSize(selected) / 2
  const half = size / 2 - PIN_STROKE
  ctx.save()
  ctx.scale(pixelRatio, pixelRatio)

  if (selected) {
    shapePath(ctx, band, centre, half + OUTLINE_SELECTED / 2 + PIN_STROKE)
    ctx.lineWidth = OUTLINE_SELECTED
    ctx.strokeStyle = colors.text
    ctx.setLineDash([])
    ctx.stroke()
  }

  shapePath(ctx, band, centre, half)
  ctx.fillStyle = band === 'none' ? colors.surface : colors[band]
  ctx.fill()
  ctx.lineWidth = PIN_STROKE
  ctx.strokeStyle = colors.text
  ctx.stroke()

  if (band === 'none') {
    shapePath(ctx, band, centre, half - PIN_STROKE - BORDER_THICK / 2)
    ctx.lineWidth = BORDER_THICK
    ctx.strokeStyle = colors.unclassified
    ctx.setLineDash([2, 2])
    ctx.stroke()
    ctx.setLineDash([])
  }

  ctx.font = `700 12px ${FONT}`
  ctx.textAlign = 'center'
  ctx.textBaseline = 'middle'
  ctx.fillStyle = band === 'none' ? colors.unclassified : colors.onPriority
  ctx.fillText(priority === null ? '…' : String(priority), centre, centre + 0.5)
  ctx.restore()
}

export interface DrawClusterOptions {
  count: number
  band: BandKey
  pixelRatio: number
  colors: PinColors
}

const CLUSTER_GAP = 4
const BADGE_PAD = 6
const BADGE_HEIGHT = 20
const BADGE_FONT = `600 12px ${FONT}`

function clusterCircle(count: number): number {
  return count < 10 ? PIN_SIZE : PIN_SIZE_LG
}

// Symmetric around the circle so the image's centre sits on the cluster's point; the badge is on the right.
export function clusterCanvasSize(ctx: CanvasRenderingContext2D, count: number, band: BandKey) {
  ctx.font = BADGE_FONT
  const badgeWidth = ctx.measureText(BAND_LABEL[band]).width + BADGE_PAD * 2
  const circle = clusterCircle(count)
  return { width: 2 * (circle / 2 + CLUSTER_GAP + badgeWidth) + 2 * BORDER_THICK, height: circle + 2 * BORDER_THICK, badgeWidth }
}

const BADGE_COLORS = (colors: PinColors): Record<BandKey, [string, string]> => ({
  high: [colors.highBg, colors.danger],
  medium: [colors.mediumBg, colors.mediumText],
  low: [colors.lowBg, colors.lowText],
  none: [colors.sunken, colors.textSecondary],
})

// A neutral circle with the count, plus a badge in the highest band's tint with its word: "(12) High".
export function drawCluster(ctx: CanvasRenderingContext2D, { count, band, pixelRatio, colors }: DrawClusterOptions) {
  const { width, height, badgeWidth } = clusterCanvasSize(ctx, count, band)
  const circle = clusterCircle(count)
  const cx = width / 2
  const cy = height / 2
  ctx.save()
  ctx.scale(pixelRatio, pixelRatio)

  ctx.beginPath()
  ctx.arc(cx, cy, circle / 2 - BORDER_THICK / 2, 0, Math.PI * 2)
  ctx.fillStyle = colors.surface
  ctx.fill()
  ctx.lineWidth = BORDER_THICK
  ctx.strokeStyle = colors.text
  ctx.setLineDash([])
  ctx.stroke()

  ctx.textAlign = 'center'
  ctx.textBaseline = 'middle'
  ctx.font = `700 14px ${FONT}`
  ctx.fillStyle = colors.text
  ctx.fillText(count > MAX_CLUSTER_LABEL ? `${MAX_CLUSTER_LABEL}+` : String(count), cx, cy + 0.5)

  const [background, foreground] = BADGE_COLORS(colors)[band]
  const badgeX = cx + circle / 2 + CLUSTER_GAP
  ctx.beginPath()
  ctx.rect(badgeX, cy - BADGE_HEIGHT / 2, badgeWidth, BADGE_HEIGHT)
  ctx.fillStyle = background
  ctx.fill()
  ctx.font = BADGE_FONT
  ctx.fillStyle = foreground
  ctx.fillText(BAND_LABEL[band], badgeX + badgeWidth / 2, cy + 0.5)
  ctx.restore()
}

// Draws the image an id names, for MapLibre's addImage. Null for ids that aren't ours or without a 2D canvas.
export function renderImage(id: string, pixelRatio: number): ImageData | null {
  const parsed = parseImageId(id)
  if (!parsed) return null
  const canvas = document.createElement('canvas')
  const ctx = canvas.getContext('2d')
  if (!ctx) return null
  const colors = readPinColors()

  let width: number
  let height: number
  if (parsed.kind === 'pin') {
    width = height = pinCanvasSize(parsed.selected)
  } else {
    ;({ width, height } = clusterCanvasSize(ctx, parsed.count, parsed.band))
  }
  canvas.width = Math.ceil(width * pixelRatio)
  canvas.height = Math.ceil(height * pixelRatio)

  if (parsed.kind === 'pin') {
    drawPin(ctx, { band: parsed.band, priority: parsed.priority, selected: parsed.selected, pixelRatio, colors })
  } else {
    drawCluster(ctx, { count: parsed.count, band: parsed.band, pixelRatio, colors })
  }
  return ctx.getImageData(0, 0, canvas.width, canvas.height)
}
