import { X } from 'lucide-react'
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Link } from 'react-router'
import { OUTSIDE_MODAL_ATTRIBUTE } from './Dialog'
import styles from './Toast.module.css'
import { ToastContext, type ToastInput } from './useToast'

// How long a toast without a link stays (design: Toasts, "others stay 6 s"). A JS timer, so not a CSS token.
export const TOAST_DURATION_MS = 6_000

interface ToastItem extends ToastInput {
  id: number
}

function ToastView({ toast, onDismiss }: { toast: ToastItem; onDismiss: (id: number) => void }) {
  const sticky = toast.link !== undefined
  const [paused, setPaused] = useState(false)
  const remaining = useRef(TOAST_DURATION_MS)

  useEffect(() => {
    if (sticky || paused) return
    const startedAt = Date.now()
    const timer = setTimeout(() => onDismiss(toast.id), remaining.current)
    return () => {
      clearTimeout(timer)
      remaining.current -= Date.now() - startedAt
    }
  }, [sticky, paused, onDismiss, toast.id])

  return (
    <li
      className={styles.toast}
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
      onKeyDown={(event) => {
        if (event.key === 'Escape') {
          event.stopPropagation()
          onDismiss(toast.id)
        }
      }}
    >
      <p className={styles.message}>{toast.message}</p>
      {toast.link && (
        <Link className={styles.link} to={toast.link.to} aria-label={toast.link.ariaLabel}>
          {toast.link.label}
        </Link>
      )}
      <button type="button" className={styles.dismiss} aria-label="Dismiss" onClick={() => onDismiss(toast.id)}>
        <X className={styles.dismissIcon} aria-hidden="true" focusable="false" />
      </button>
    </li>
  )
}

// One polite live region for every toast on a dispatcher page (design: Accessibility). Mount once per page. It
// lives in its own body-level host that a Dialog leaves out of `inert`, so a toast shown as a dialog closes is heard.
export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([])
  const nextId = useRef(0)
  const [host] = useState(() => {
    const element = document.createElement('div')
    element.setAttribute(OUTSIDE_MODAL_ATTRIBUTE, '')
    return element
  })
  useLayoutEffect(() => {
    document.body.appendChild(host)
    return () => host.remove()
  }, [host])

  const dismiss = useCallback((id: number) => setToasts((current) => current.filter((toast) => toast.id !== id)), [])
  const api = useMemo(
    () => ({
      show: (toast: ToastInput) => {
        nextId.current += 1
        const id = nextId.current
        setToasts((current) => [...current, { ...toast, id }])
      },
    }),
    [],
  )

  return (
    <ToastContext.Provider value={api}>
      {children}
      {createPortal(
        <div className={styles.region} role="status" aria-live="polite">
          <ul className={styles.list}>
            {toasts.map((toast) => (
              <ToastView key={toast.id} toast={toast} onDismiss={dismiss} />
            ))}
          </ul>
        </div>,
        host,
      )}
    </ToastContext.Provider>
  )
}
