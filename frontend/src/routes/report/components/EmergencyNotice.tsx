import { Phone, TriangleAlert } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import styles from './EmergencyNotice.module.css'

// The only emergency elements this prototype has (CLAUDE.md): a static notice and, when extraction flags
// people_in_danger, a banner. Neither dispatches anything.

export const EMERGENCY_NOTICE_TEXT =
  'If anyone is hurt, or a power line is down on a person, car or building, call 911 now. This form is not watched as an emergency line.'

// Calm on purpose, never red, so people don't learn to ignore it (design: shared elements).
export function EmergencyNotice() {
  return (
    <aside className={styles.notice} aria-label="Emergencies">
      <p className={styles.noticeText}>
        <Phone className={styles.noticeIcon} aria-hidden="true" focusable="false" />
        <span>{EMERGENCY_NOTICE_TEXT}</span>
      </p>
      <a className={styles.callLink} href="tel:911">
        Call 911
      </a>
    </aside>
  )
}

// --space-12 in tokens.md. CSS variables can't be read from a scroll handler cheaply, so the value is repeated.
export const BANNER_COLLAPSE_SCROLL_PX = 48

// Rendered first in the DOM, so its Call 911 button is the first Tab stop. role="alert" announces it once;
// focus is deliberately not moved, which would announce it twice.
export function EmergencyBanner() {
  const ref = useRef<HTMLDivElement>(null)
  const [collapsed, setCollapsed] = useState(false)

  useEffect(() => {
    const onScroll = () => setCollapsed(window.scrollY > BANNER_COLLAPSE_SCROLL_PX)
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [])

  // WCAG 2.4.11: a focused element must never hide under the sticky banner.
  useEffect(() => {
    const root = document.documentElement
    const height = ref.current?.offsetHeight ?? 0
    root.style.scrollPaddingTop = `${height}px`
    return () => {
      root.style.scrollPaddingTop = ''
    }
  }, [collapsed])

  return (
    <div ref={ref} role="alert" className={[styles.banner, collapsed ? styles.collapsed : ''].filter(Boolean).join(' ')}>
      <p className={styles.bannerText}>
        <TriangleAlert className={styles.bannerIcon} aria-hidden="true" focusable="false" />
        {collapsed ? (
          <span>Possible emergency</span>
        ) : (
          <span>This may be an emergency. Call 911 now. Don&apos;t wait for this report to be reviewed.</span>
        )}
      </p>
      <a className={styles.bannerCall} href="tel:911">
        <Phone className={styles.bannerIcon} aria-hidden="true" focusable="false" />
        Call 911
      </a>
    </div>
  )
}
