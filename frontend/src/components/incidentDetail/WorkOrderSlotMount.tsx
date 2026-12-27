import type { IncidentDetail } from '../../types/incident'
import { WorkOrderSlot } from '../workOrder/WorkOrderSlot'

export interface WorkOrderSlotMountProps {
  incident: IncidentDetail
  // True while the split toolbar shows: the slot's main button drops to secondary, so the page keeps one primary.
  primaryDemoted: boolean
}

// The top of the incident page's right column belongs to Feature 8 (design: work-order.md §1). This seam keeps the
// incident page from importing Feature 8's components directly.
export function WorkOrderSlotMount({ incident, primaryDemoted }: WorkOrderSlotMountProps) {
  return <WorkOrderSlot incident={incident} primaryDemoted={primaryDemoted} />
}
