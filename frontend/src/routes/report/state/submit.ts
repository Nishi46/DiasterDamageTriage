import { ApiError, type ApiErrorDetail } from '../../../lib/api'

// One request plus up to three retries after a network error or a 5xx (plan: *Spec issues found* 5).
export const RETRY_DELAYS_MS = [2_000, 5_000, 10_000] as const
// A 429 asking for at most this long is waited out and sent again automatically (design screen 2).
export const AUTO_RATE_LIMIT_WAIT_MAX_S = 60
// Stops a server that keeps answering 429 from holding the resident forever.
const MAX_RATE_LIMIT_WAITS = 3

export type SubmitOutcome<T> =
  | { kind: 'sent'; value: T }
  | { kind: 'networkFailed' }
  | { kind: 'rateLimited'; retryAfterS?: number }
  | { kind: 'passcodeInvalid' }
  | { kind: 'rejected'; status: number; code?: string; message: string; details: ApiErrorDetail[] }

export type SubmitEvent =
  | { type: 'attempt'; number: number }
  | { type: 'retrying'; retry: number; of: number }
  | { type: 'rateLimitWait'; seconds: number }

export interface SubmitWithRetryOptions {
  sleep: (ms: number) => Promise<void>
  onEvent?: (event: SubmitEvent) => void
}

function isRetryable(error: ApiError): boolean {
  return error.status === 0 || error.status >= 500
}

// `send` must reuse the same client_submission_id on every call, so a retry after a lost response is a repeat
// the server answers with the stored report (idempotent by ID).
export async function submitWithRetry<T>(
  send: () => Promise<T>,
  { sleep, onEvent }: SubmitWithRetryOptions,
): Promise<SubmitOutcome<T>> {
  let retriesUsed = 0
  let rateLimitWaits = 0
  let attempt = 0

  for (;;) {
    attempt += 1
    onEvent?.({ type: 'attempt', number: attempt })
    try {
      return { kind: 'sent', value: await send() }
    } catch (error) {
      if (!(error instanceof ApiError)) throw error

      if (isRetryable(error)) {
        if (retriesUsed >= RETRY_DELAYS_MS.length) return { kind: 'networkFailed' }
        const delay = RETRY_DELAYS_MS[retriesUsed]
        retriesUsed += 1
        onEvent?.({ type: 'retrying', retry: retriesUsed, of: RETRY_DELAYS_MS.length })
        await sleep(delay)
        continue
      }

      if (error.status === 429) {
        const wait = error.retryAfterS
        if (wait === undefined || wait > AUTO_RATE_LIMIT_WAIT_MAX_S || rateLimitWaits >= MAX_RATE_LIMIT_WAITS) {
          return { kind: 'rateLimited', retryAfterS: wait }
        }
        rateLimitWaits += 1
        onEvent?.({ type: 'rateLimitWait', seconds: wait })
        await sleep(wait * 1000)
        continue
      }

      if (error.status === 401 && error.code === 'PASSCODE_INVALID') return { kind: 'passcodeInvalid' }

      return { kind: 'rejected', status: error.status, code: error.code, message: error.message, details: error.details }
    }
  }
}
