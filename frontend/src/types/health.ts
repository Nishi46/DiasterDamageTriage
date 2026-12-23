export type HealthStatus = 'ok' | 'degraded'

export interface QueueCounts {
  pending: number
  processing: number
  done: number
  failed: number
}

export interface HealthResponse {
  status: HealthStatus
  database: string
  // Extension name to version, or "missing".
  extensions: Record<string, string>
  queue: QueueCounts
}
