import { ChevronUp, ChevronsUp, Minus, type LucideIcon } from 'lucide-react'
import type { PriorityBand } from '../types/incident'

// Presentation-only bands. The backend has the same boundaries in app/domain/incidents.py (task 8); change both.
export const BAND_HIGH_MIN = 70
export const BAND_MEDIUM_MIN = 40

// 'none' is "Not ranked": priority is null until Feature 6 ranks the incident (contracts R12).
export type BandKey = PriorityBand | 'none'

export function priorityBand(priority: number | null): PriorityBand | null {
  if (priority === null) return null
  if (priority >= BAND_HIGH_MIN) return 'high'
  if (priority >= BAND_MEDIUM_MIN) return 'medium'
  return 'low'
}

export function bandKey(band: PriorityBand | null): BandKey {
  return band ?? 'none'
}

export const BAND_LABEL: Record<BandKey, string> = {
  high: 'High',
  medium: 'Medium',
  low: 'Low',
  none: 'Not ranked',
}

// Not ranked has no icon: its "…" and dotted pin carry the meaning.
export const BAND_ICON: Record<PriorityBand, LucideIcon> = {
  high: ChevronsUp,
  medium: ChevronUp,
  low: Minus,
}

// Used by map clusters to colour a bubble by its highest band.
export const BAND_RANK: Record<BandKey, number> = { high: 3, medium: 2, low: 1, none: 0 }

export function bandFromRank(rank: number): BandKey {
  if (rank >= BAND_RANK.high) return 'high'
  if (rank >= BAND_RANK.medium) return 'medium'
  if (rank >= BAND_RANK.low) return 'low'
  return 'none'
}
