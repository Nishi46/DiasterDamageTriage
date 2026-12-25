import type { IncidentDetail } from '../types/incident'

export interface ReconciledSelection {
  kept: Set<string>
  // Selected reports that left the incident (or can't be selected any more); the page says so above the toolbar.
  dropped: number
}

// After Reload: selected reports still in this open incident stay selected, the rest are dropped (design: Banners).
export function reconcileSelection(selected: ReadonlySet<string>, next: IncidentDetail): ReconciledSelection {
  const here = new Set(next.status === 'open' ? next.reports.map((report) => report.id) : [])
  const kept = new Set([...selected].filter((id) => here.has(id)))
  return { kept, dropped: selected.size - kept.size }
}
