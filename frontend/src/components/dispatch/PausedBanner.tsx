import { CirclePause } from 'lucide-react'
import { formatClockTime } from '../../lib/incidentLabels'
import type { QueueStats } from '../../types/incident'
import { StatusLine } from '../ui/StatusLine'
import styles from './PausedBanner.module.css'

export interface PausedBannerProps {
  stats: QueueStats | null
}

// Only the daily budget shows the banner. A per-minute rate-limit pause clears within a minute and recurs all
// through a storm, so a banner for it would flicker (week-2 review); an unknown reason is treated the same way.
function pausedBannerText(stats: QueueStats | null): string | null {
  if (!stats?.extractionPaused || stats.reason !== 'daily_budget') return null
  const base = 'Extraction is paused: daily model limit reached. Reports are saved and will be processed when it resumes'
  return stats.resumesAt ? `${base} (about ${formatClockTime(stats.resumesAt)}).` : `${base}.`
}

// The extraction-paused line under the header (contracts R7, design Screen B). Not dismissible, never held.
// The live region stays mounted so the banner appearing is announced.
export function PausedBanner({ stats }: PausedBannerProps) {
  const text = pausedBannerText(stats)
  return (
    <div role="status" aria-live="polite">
      {text && (
        <StatusLine tone="warning" icon={CirclePause} className={styles.banner}>
          {text}
        </StatusLine>
      )}
    </div>
  )
}
