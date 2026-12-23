import { useEffect, useRef } from 'react'
import { Button } from '../../../components/ui/Button'
import styles from './SendBar.module.css'

export type SendBarHint = 'needContent' | 'photoPreparing' | null

export interface SendBarProps {
  label: string
  hint: SendBarHint
  ariaDisabled: boolean
  busy: boolean
  onSend: () => void
  // Tapped while not ready with no content: the parent moves focus to the photo picker.
  onFocusPhoto: () => void
}

const HINT_TEXT: Record<Exclude<SendBarHint, null>, string> = {
  needContent: 'Add a photo or a description to send.',
  photoPreparing: 'Wait for the photo to finish…',
}

const HINT_ID = 'report-send-hint'

// Sticky at the bottom below --bp-tablet, inline from there (CSS). W1 keeps it sticky while the keyboard is open:
// useKeyboardOpen (task 47) is in the cut tier.
export function SendBar({ label, hint, ariaDisabled, busy, onSend, onFocusPhoto }: SendBarProps) {
  const ref = useRef<HTMLDivElement>(null)

  // WCAG 2.4.11: the page reserves the bar's height, so a focused field is never hidden behind it.
  useEffect(() => {
    const bar = ref.current
    if (!bar) return
    const root = document.documentElement
    const apply = () => {
      root.style.scrollPaddingBottom = `${bar.offsetHeight}px`
    }
    apply()
    const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(apply) : null
    observer?.observe(bar)
    return () => {
      observer?.disconnect()
      root.style.scrollPaddingBottom = ''
    }
  }, [])

  const onBlockedClick = () => {
    // While a photo prepares, focus stays on the button and the hint (a live region) says why.
    if (hint === 'needContent') onFocusPhoto()
  }

  return (
    <div ref={ref} className={styles.bar}>
      <p id={HINT_ID} className={styles.hint} aria-live="polite">
        {hint ? HINT_TEXT[hint] : ''}
      </p>
      <Button
        size="lg"
        fullWidth
        ariaDisabled={ariaDisabled}
        busy={busy}
        onBlockedClick={onBlockedClick}
        onClick={onSend}
        aria-describedby={hint ? HINT_ID : undefined}
      >
        {label}
      </Button>
    </div>
  )
}
