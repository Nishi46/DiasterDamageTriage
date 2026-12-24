import type { ReactNode } from 'react'
import styles from './DispatchHeader.module.css'

export interface DispatchHeaderProps {
  title: string
  connection: ReactNode
  queue: ReactNode
  // Feature 9's running-replay chip; empty until then.
  replayChip?: ReactNode
  user: ReactNode
}

// The dispatcher's header bar (design, Screen B): title, connection, queue badge, replay chip, user.
export function DispatchHeader({ title, connection, queue, replayChip, user }: DispatchHeaderProps) {
  return (
    <header className={styles.header}>
      <p className={styles.title}>{title}</p>
      <div className={styles.status}>
        {connection}
        {queue}
        {replayChip}
      </div>
      <div className={styles.user}>{user}</div>
    </header>
  )
}
