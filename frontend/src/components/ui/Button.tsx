import type { LucideIcon } from 'lucide-react'
import type { ButtonHTMLAttributes, MouseEvent, Ref } from 'react'
import styles from './Button.module.css'

export type ButtonVariant = 'primary' | 'secondary' | 'text' | 'danger-text'
export type ButtonSize = 'default' | 'lg'

// `disabled` is left out on purpose: a disabled button drops focus and hides its hint from screen readers.
export interface ButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'disabled'> {
  variant?: ButtonVariant
  size?: ButtonSize
  // Looks disabled and ignores clicks, but stays focusable (aria-disabled).
  ariaDisabled?: boolean
  // Called instead of onClick while ariaDisabled, for example to move focus to the missing field.
  onBlockedClick?: (event: MouseEvent<HTMLButtonElement>) => void
  busy?: boolean
  icon?: LucideIcon
  fullWidth?: boolean
  ref?: Ref<HTMLButtonElement>
}

const VARIANT_CLASS: Record<ButtonVariant, string> = {
  primary: styles.primary,
  secondary: styles.secondary,
  text: styles.text,
  'danger-text': styles.dangerText,
}

export function Button({
  variant = 'primary',
  size = 'default',
  ariaDisabled = false,
  onBlockedClick,
  busy = false,
  icon: Icon,
  fullWidth = false,
  type = 'button',
  className,
  onClick,
  children,
  ...rest
}: ButtonProps) {
  const classes = [
    styles.button,
    VARIANT_CLASS[variant],
    size === 'lg' ? styles.sizeLg : styles.sizeDefault,
    fullWidth ? styles.fullWidth : undefined,
    className,
  ]
    .filter(Boolean)
    .join(' ')

  const handleClick = (event: MouseEvent<HTMLButtonElement>) => {
    if (ariaDisabled) {
      // Also stops a submit button from submitting its form.
      event.preventDefault()
      onBlockedClick?.(event)
      return
    }
    onClick?.(event)
  }

  return (
    <button
      {...rest}
      type={type}
      className={classes}
      aria-disabled={ariaDisabled || undefined}
      aria-busy={busy || undefined}
      onClick={handleClick}
    >
      {Icon && <Icon className={styles.icon} aria-hidden="true" focusable="false" />}
      {children}
    </button>
  )
}
