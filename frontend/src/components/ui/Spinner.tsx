import { Ellipsis, LoaderCircle } from 'lucide-react'
import { useReducedMotion } from '../../hooks/useReducedMotion'
import styles from './Spinner.module.css'

export interface SpinnerProps {
  // Visible text beside the icon. The icon itself is decorative.
  label?: string
  className?: string
}

export function Spinner({ label, className }: SpinnerProps) {
  const reducedMotion = useReducedMotion()
  const Icon = reducedMotion ? Ellipsis : LoaderCircle

  return (
    <span className={[styles.spinner, className].filter(Boolean).join(' ')}>
      <Icon
        className={reducedMotion ? styles.icon : `${styles.icon} ${styles.spin}`}
        aria-hidden="true"
        focusable="false"
      />
      {label && <span>{label}</span>}
    </span>
  )
}
