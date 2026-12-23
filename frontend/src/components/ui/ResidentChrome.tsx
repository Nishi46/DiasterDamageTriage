import type { ReactNode } from 'react'
import styles from './ResidentChrome.module.css'

// Resident views only. Feature 4 builds its own dispatcher header.

export function ResidentHeader({ townName }: { townName?: string }) {
  return (
    <header className={styles.header}>
      <p className={styles.headerText}>{townName ? `Storm Damage Reports · ${townName}` : 'Storm Damage Reports'}</p>
    </header>
  )
}

// Contracts R10: every resident view carries this, so nothing suggests the town runs the prototype.
export function PrototypeFooter({ townName }: { townName?: string }) {
  const text = townName
    ? `Portfolio prototype · not operated by ${townName} · reports are not monitored`
    : 'Portfolio prototype · reports are not monitored'
  return (
    <footer className={styles.footer}>
      <p className={styles.footerText}>{text}</p>
    </footer>
  )
}

export interface ResidentChromeProps {
  townName?: string
  children: ReactNode
  // Extra content below the footer, such as the sticky send bar.
  after?: ReactNode
}

export function ResidentChrome({ townName, children, after }: ResidentChromeProps) {
  return (
    <div className={styles.chrome}>
      <ResidentHeader townName={townName} />
      <main className={styles.main}>{children}</main>
      <PrototypeFooter townName={townName} />
      {after}
    </div>
  )
}
