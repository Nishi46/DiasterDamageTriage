import { CloudOff, Radio, RefreshCw, type LucideIcon } from 'lucide-react'
import { useState } from 'react'
import { formatClockTime } from '../../lib/incidentLabels'
import type { StreamState } from '../../types/incident'
import { Button } from '../ui/Button'
import styles from './ConnectionIndicator.module.css'

export interface ConnectionIndicatorProps {
  state: StreamState
  // When the list last loaded, for "Offline · data from 14:32".
  lastDataAt: number | null
  onReconnect: () => void
}

const ICON: Record<StreamState, LucideIcon> = {
  connecting: RefreshCw,
  live: Radio,
  reconnecting: RefreshCw,
  offline: CloudOff,
}

function label(state: StreamState, lastDataAt: number | null): string {
  switch (state) {
    case 'connecting':
      return 'Connecting…'
    case 'live':
      return 'Live'
    case 'reconnecting':
      return 'Reconnecting…'
    case 'offline':
      return lastDataAt === null ? 'Offline' : `Offline · data from ${formatClockTime(lastDataAt)}`
  }
}

function announcementFor(state: StreamState, lastDataAt: number | null): string {
  switch (state) {
    case 'connecting':
      return ''
    case 'live':
      return 'Live again.'
    case 'reconnecting':
      return 'Connection lost. Reconnecting…'
    case 'offline':
      return lastDataAt === null ? 'Offline.' : `Offline. Showing data from ${formatClockTime(lastDataAt)}.`
  }
}

// The stream's state in the header (design, Screen B): an icon plus a word, never colour alone. Changes are announced
// politely, except the first Live, which is just the page working.
export function ConnectionIndicator({ state, lastDataAt, onReconnect }: ConnectionIndicatorProps) {
  const [shownState, setShownState] = useState(state)
  const [beenLive, setBeenLive] = useState(state === 'live')
  const [announcement, setAnnouncement] = useState('')

  if (state !== shownState) {
    setShownState(state)
    if (state === 'live' && !beenLive) setBeenLive(true)
    else setAnnouncement(announcementFor(state, lastDataAt))
  }

  const Icon = ICON[state]
  return (
    <div className={styles.indicator}>
      <span className={`${styles.state} ${styles[state]}`} data-connection={state}>
        <Icon className={styles.icon} aria-hidden="true" focusable="false" />
        <span>{label(state, lastDataAt)}</span>
      </span>
      {state === 'offline' && (
        <Button variant="secondary" onClick={onReconnect}>
          Reconnect
        </Button>
      )}
      <div role="status" aria-live="polite" className="visually-hidden">
        {announcement}
      </div>
    </div>
  )
}
