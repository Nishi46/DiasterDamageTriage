import { useQuery } from '@tanstack/react-query'
import { me } from '../api/auth'

export const sessionKey = ['session'] as const

// GET /auth/me. A 401 means "not signed in"; RequireSession turns it into a redirect.
// The answer stays fresh until a data query gets a 401: the dispatch query client then invalidates it,
// which re-checks whatever the stale time. Without this, every screen that reads the session re-asks.
const SESSION_STALE_MS = Infinity

export function useSession() {
  return useQuery({
    queryKey: sessionKey,
    queryFn: ({ signal }) => me(signal),
    retry: false,
    staleTime: SESSION_STALE_MS,
  })
}

// Remembers, per browser tab, that this tab had a session, so a later 401 can say "Your session ended"
// instead of greeting a first visit with that line.
const HAD_SESSION_KEY = 'dispatch.hadSession'

function storage(): Storage | null {
  try {
    return window.sessionStorage
  } catch {
    // Storage can be blocked (private modes, policies); the expired line is a nicety, so do without it.
    return null
  }
}

export function markHadSession() {
  storage()?.setItem(HAD_SESSION_KEY, '1')
}

export function hadSessionInThisTab(): boolean {
  return storage()?.getItem(HAD_SESSION_KEY) === '1'
}

export function forgetSession() {
  storage()?.removeItem(HAD_SESSION_KEY)
}
