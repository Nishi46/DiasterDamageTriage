import { ApiError, DEFAULT_ERROR_MESSAGE, getJson } from '../lib/api'
import type { Bbox, LngLat } from '../lib/geo'

// GET /api/v1/config: the public settings (contracts R9, R11). Keys arrive camelCase from the shared client.
export interface AppConfig {
  townName: string
  townBbox: Bbox
  townCenter: LngLat
  passcodeRequired: boolean
  voiceEnabled: boolean
  goodAccuracyM: number
  maxPhotoBytes: number
  maxTextLength: number
}

// Used only when the server leaves a field out; the server's values win.
const FALLBACKS = {
  passcodeRequired: false,
  voiceEnabled: false,
  goodAccuracyM: 100,
  maxPhotoBytes: 10 * 1024 * 1024,
  maxTextLength: 2000,
} as const

function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value)
}

function numbers(value: unknown, length: number): number[] | null {
  return Array.isArray(value) && value.length === length && value.every(isFiniteNumber) ? value : null
}

function positive(value: unknown, fallback: number): number {
  return isFiniteNumber(value) && value > 0 ? value : fallback
}

// Returns null when a field the app can't run without is missing or malformed.
export function parseAppConfig(raw: unknown): AppConfig | null {
  if (typeof raw !== 'object' || raw === null) return null
  const body = raw as Record<string, unknown>

  const townName = typeof body.townName === 'string' ? body.townName.trim() : ''
  const bbox = numbers(body.townBbox, 4)
  const center = numbers(body.townCenter, 2)
  if (!townName || !bbox || !center) return null
  const [minLon, minLat, maxLon, maxLat] = bbox
  if (minLon >= maxLon || minLat >= maxLat) return null

  return {
    townName,
    townBbox: [minLon, minLat, maxLon, maxLat],
    townCenter: [center[0], center[1]],
    passcodeRequired: typeof body.passcodeRequired === 'boolean' ? body.passcodeRequired : FALLBACKS.passcodeRequired,
    voiceEnabled: typeof body.voiceEnabled === 'boolean' ? body.voiceEnabled : FALLBACKS.voiceEnabled,
    goodAccuracyM: positive(body.goodAccuracyM, FALLBACKS.goodAccuracyM),
    maxPhotoBytes: positive(body.maxPhotoBytes, FALLBACKS.maxPhotoBytes),
    maxTextLength: positive(body.maxTextLength, FALLBACKS.maxTextLength),
  }
}

export async function getConfig(signal?: AbortSignal): Promise<AppConfig> {
  const raw = await getJson<unknown>('/api/v1/config', { signal })
  const config = parseAppConfig(raw)
  if (!config) throw new ApiError(DEFAULT_ERROR_MESSAGE, 200, { code: 'INVALID_CONFIG', body: raw })
  return config
}
