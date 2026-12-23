import { useEffect, type ReactNode } from 'react'
import { Navigate, useLocation } from 'react-router'
import { Button } from '../../components/ui/Button'
import { Spinner } from '../../components/ui/Spinner'
import { StatusLine } from '../../components/ui/StatusLine'
import { hadSessionInThisTab, markHadSession, useSession } from '../../hooks/useSession'
import { ApiError, DEFAULT_ERROR_MESSAGE } from '../../lib/api'
import styles from './RequireSession.module.css'

function loginPath(next: string, expired: boolean): string {
  const search = new URLSearchParams({ next })
  if (expired) search.set('reason', 'expired')
  return `/dispatch/login?${search.toString()}`
}

// Guards the dispatcher screens. A 401 at any time (also on a later refetch) goes to login, keeping the path and
// its filter query in `next` so the dispatcher comes back to the same view (spec edge case 4).
export function RequireSession({ children }: { children: ReactNode }) {
  const session = useSession()
  const location = useLocation()
  const signedIn = session.isSuccess && !session.isError

  useEffect(() => {
    if (signedIn) markHadSession()
  }, [signedIn])

  if (session.isError) {
    const error = session.error
    if (error instanceof ApiError && error.status === 401) {
      return <Navigate to={loginPath(location.pathname + location.search, hadSessionInThisTab())} replace />
    }
    return (
      <main className={styles.page}>
        <StatusLine
          tone="danger"
          action={
            <Button variant="secondary" onClick={() => void session.refetch()}>
              Retry
            </Button>
          }
        >
          {error instanceof Error && error.message ? error.message : DEFAULT_ERROR_MESSAGE}
        </StatusLine>
      </main>
    )
  }

  if (session.isPending) {
    return (
      <main className={styles.page} aria-busy="true">
        <Spinner label="Checking your sign-in…" />
      </main>
    )
  }

  return children
}
