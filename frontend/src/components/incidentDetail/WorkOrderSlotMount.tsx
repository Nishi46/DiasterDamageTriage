import type { IncidentDetail } from '../../types/incident'

export interface WorkOrderSlotMountProps {
  incident: IncidentDetail
  // True while the split toolbar shows: the slot's main button drops to secondary, so the page keeps one primary.
  primaryDemoted: boolean
}

// The top of the incident page's right column belongs to Feature 8 (design: Work order slot; work-order.md §1).
// Feature 8 points this at components/workOrder/WorkOrderSlot.tsx with these same props. Until then it renders
// nothing: the design says the slot never ships as a placeholder.
export function WorkOrderSlotMount(props: WorkOrderSlotMountProps) {
  void props
  return null
}
