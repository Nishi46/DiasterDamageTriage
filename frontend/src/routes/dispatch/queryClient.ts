import { MutationCache, QueryCache, QueryClient } from '@tanstack/react-query'
import { sessionKey } from '../../hooks/useSession'
import { ApiError } from '../../lib/api'

const MAX_RETRIES = 2

function shouldRetry(failureCount: number, error: unknown): boolean {
  // 4xx answers won't change on a retry; network errors and 5xx might (Render waking up).
  if (error instanceof ApiError && error.status >= 400 && error.status < 500) return false
  return failureCount < MAX_RETRIES
}

// One client per mount of the dispatcher screens. A 401 from any data query or action re-checks the session, and
// RequireSession then sends the dispatcher to login with `reason=expired` (spec edge case 4).
export function createDispatchQueryClient(): QueryClient {
  const client: QueryClient = new QueryClient({
    queryCache: new QueryCache({
      onError: (error, query) => {
        if (!(error instanceof ApiError) || error.status !== 401) return
        if (query.queryKey[0] === sessionKey[0]) return
        void client.invalidateQueries({ queryKey: sessionKey })
      },
    }),
    mutationCache: new MutationCache({
      onError: (error) => {
        if (error instanceof ApiError && error.status === 401) void client.invalidateQueries({ queryKey: sessionKey })
      },
    }),
    defaultOptions: { queries: { retry: shouldRetry } },
  })
  return client
}
