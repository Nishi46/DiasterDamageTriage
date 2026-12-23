import type { MapOptions } from 'maplibre-gl'
import { readTokenColor } from '../../styles/tokenColors'

export type MapStyle = Exclude<MapOptions['style'], string | undefined>

export const STYLE_TIMEOUT_MS = 5_000

// No sources, no glyphs, no sprites: nothing outside our own server. Pins are images, so they still draw with
// their numbers on --color-surface-sunken (spec edge case 11).
export function fallbackStyle() {
  return {
    version: 8,
    sources: {},
    layers: [
      { id: 'background', type: 'background', paint: { 'background-color': readTokenColor('--color-surface-sunken') } },
    ],
  } satisfies MapStyle
}

export interface LoadedStyle {
  style: MapStyle
  tilesAvailable: boolean
}

function looksLikeStyle(value: unknown): value is MapStyle {
  const body = value as { version?: unknown; layers?: unknown } | null
  return typeof body === 'object' && body !== null && body.version === 8 && Array.isArray(body.layers)
}

// We fetch the style ourselves: if MapLibre is given a URL that fails, it never fires `load` and our layers never
// appear. OpenFreeMap has no uptime guarantee, so any failure falls back to a blank background.
export async function loadStyle(url: string, { timeoutMs = STYLE_TIMEOUT_MS } = {}): Promise<LoadedStyle> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  try {
    const response = await fetch(url, { signal: controller.signal })
    if (!response.ok) return { style: fallbackStyle(), tilesAvailable: false }
    const body: unknown = JSON.parse(await response.text())
    return looksLikeStyle(body) ? { style: body, tilesAvailable: true } : { style: fallbackStyle(), tilesAvailable: false }
  } catch {
    // Network error, timeout or a body that isn't JSON: the fallback is the designed state, not an error.
    return { style: fallbackStyle(), tilesAvailable: false }
  } finally {
    clearTimeout(timer)
  }
}
