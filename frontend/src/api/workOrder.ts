import { getJson, postJson } from '../lib/api'
import type {
  DraftWorkOrderResponse,
  RefreshWorkOrderResponse,
  RejectWorkOrderRequest,
  UpdateWorkOrderRequest,
  WorkOrderVersionRequest,
  WorkOrderView,
} from '../types/workOrder'

// Feature 8. Every response is the read shape, so callers can put it straight into the ['workOrder', id] cache.

export function draftWorkOrder(incidentId: string): Promise<DraftWorkOrderResponse> {
  return postJson<DraftWorkOrderResponse>('/api/v1/work-order/draft', { incidentId })
}

export function getWorkOrder(id: string, signal?: AbortSignal): Promise<WorkOrderView> {
  return getJson<WorkOrderView>(`/api/v1/work-order?id=${encodeURIComponent(id)}`, { signal })
}

export function updateWorkOrder(request: UpdateWorkOrderRequest): Promise<WorkOrderView> {
  return postJson<WorkOrderView>('/api/v1/work-order/update', request)
}

export async function refreshWorkOrder(request: WorkOrderVersionRequest): Promise<RefreshWorkOrderResponse> {
  const response = await postJson<Partial<RefreshWorkOrderResponse> & WorkOrderView>('/api/v1/work-order/refresh', request)
  return {
    ...response,
    changes: { updated: response.changes?.updated ?? [], kept: response.changes?.kept ?? [] },
  }
}

export function approveWorkOrder(request: WorkOrderVersionRequest): Promise<WorkOrderView> {
  return postJson<WorkOrderView>('/api/v1/work-order/approve', request)
}

export function rejectWorkOrder(request: RejectWorkOrderRequest): Promise<WorkOrderView> {
  return postJson<WorkOrderView>('/api/v1/work-order/reject', request)
}
