import { ArrowUp } from 'lucide-react'
import { useState } from 'react'
import type { HeldPillContent } from '../../hooks/useHeldList'
import styles from './HeldPill.module.css'

export interface HeldPillProps {
  pill: HeldPillContent | null
  onShow: () => void
}

function spoken(text: string): string {
  return `${text.replace(/ — show$/, '')}. Select show to apply them.`
}

// The sticky "4 updates · 1 new High — show" button above the held rows (design, Screen D). Its live region stays
// mounted and speaks once when the pill appears, then again only when a new High arrives.
export function HeldPill({ pill, onShow }: HeldPillProps) {
  const [announcement, setAnnouncement] = useState('')
  const [lastHigh, setLastHigh] = useState<number | null>(null)

  if (pill === null) {
    if (lastHigh !== null) {
      setLastHigh(null)
      setAnnouncement('')
    }
  } else if (lastHigh === null || pill.newHigh > lastHigh) {
    setLastHigh(pill.newHigh)
    setAnnouncement(spoken(pill.text))
  } else if (pill.newHigh < lastHigh) {
    // Applied in part elsewhere; a later new High should speak again.
    setLastHigh(pill.newHigh)
  }

  return (
    <div className={styles.wrap}>
      <div role="status" aria-live="polite" className="visually-hidden">
        {announcement}
      </div>
      {pill && (
        <button type="button" className={styles.pill} onClick={onShow}>
          <ArrowUp className={styles.icon} aria-hidden="true" focusable="false" />
          {pill.text}
        </button>
      )}
    </div>
  )
}

// The unheld list's "23 incidents updated" line, shown for a few seconds instead of row tags (design, Live updates).
export function QuietUpdates({ text }: { text: string | null }) {
  if (text === null) return null
  return <p className={styles.quiet}>{text}</p>
}
