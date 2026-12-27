import type { IncidentNow, StaleReason, WorkOrder } from '../types/workOrder'
import { reportsText } from './evidence'
import { formatClockTime } from './incidentLabels'

// Only drafts can be stale; a decided order is a record of what was approved or rejected.
export function staleKind(order: WorkOrder): StaleReason | null {
  return order.status === 'draft' ? order.staleReason : null
}

// The stale banner's first sentence. D14 cut the per-fact list: it names the report-count change when there is one,
// and otherwise says only that the incident changed. `incident` is null when it's gone.
export function staleSummary(order: WorkOrder, incident: IncidentNow | null): string {
  const at = formatClockTime(order.draftedAt)
  if (incident && order.incidentReportCount !== incident.reportCount) {
    return `This draft is out of date. Since ${at}: ${reportsText(order.incidentReportCount)} → ${reportsText(incident.reportCount)}.`
  }
  return `The incident changed since ${at}.`
}
