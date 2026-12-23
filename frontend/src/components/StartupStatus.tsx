import { CloudOff } from 'lucide-react'
import type { AppConfigState } from '../lib/config/AppConfigProvider'
import { Button } from './ui/Button'
import { Spinner } from './ui/Spinner'
import styles from './StartupStatus.module.css'

export interface StartupStatusProps {
  status: Exclude<AppConfigState['status'], 'ready'>
  onRetry: () => void
}

// W1 stand-in for task 37's StartupScreen (design screen L): the loading line, the slow note and the failed state.
// The "saved report" line and the title prop arrive with task 37.
export function StartupStatus({ status, onRetry }: StartupStatusProps) {
  if (status === 'failed') {
    return (
      <div className={styles.failed}>
        <p className={styles.failedLine}>
          <CloudOff className={styles.icon} aria-hidden="true" focusable="false" />
          Couldn&apos;t reach the report service.
        </p>
        <Button size="lg" fullWidth onClick={onRetry}>
          Try again
        </Button>
      </div>
    )
  }

  return (
    <div role="status" aria-live="polite" className={styles.loading}>
      <Spinner label="Getting things ready…" />
      {status === 'slow' && (
        <p className={styles.slow}>
          This is taking longer than usual. The demo server is waking up, which can take up to a minute.
        </p>
      )}
    </div>
  )
}
