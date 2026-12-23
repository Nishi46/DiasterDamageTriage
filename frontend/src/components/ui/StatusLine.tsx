import { CircleAlert, CircleCheck, Info, TriangleAlert, type LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import styles from './StatusLine.module.css'

export type StatusTone = 'success' | 'warning' | 'neutral' | 'danger'

export interface StatusLineProps {
  tone: StatusTone
  children: ReactNode
  // Replaces the tone's default icon. Every line keeps an icon plus text, never colour alone.
  icon?: LucideIcon
  // For example a "Try again" button, placed after the text.
  action?: ReactNode
  // "polite" makes the line a role="status" region. Keep it mounted and change its text, so the change is announced.
  live?: 'polite' | 'off'
  id?: string
  className?: string
}

const DEFAULT_ICON: Record<StatusTone, LucideIcon> = {
  success: CircleCheck,
  warning: TriangleAlert,
  neutral: Info,
  danger: CircleAlert,
}

export function StatusLine({ tone, children, icon, action, live = 'off', id, className }: StatusLineProps) {
  const Icon = icon ?? DEFAULT_ICON[tone]
  const liveProps = live === 'polite' ? ({ role: 'status', 'aria-live': 'polite' } as const) : {}

  return (
    <div id={id} className={[styles.statusLine, styles[tone], className].filter(Boolean).join(' ')} {...liveProps}>
      <Icon className={styles.icon} aria-hidden="true" focusable="false" />
      <div className={styles.body}>
        <div>{children}</div>
        {action && <div className={styles.action}>{action}</div>}
      </div>
    </div>
  )
}
