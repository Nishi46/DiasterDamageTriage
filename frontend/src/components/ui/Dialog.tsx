import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
  type RefObject,
} from 'react'
import { createPortal } from 'react-dom'
import styles from './Dialog.module.css'

export interface DialogProps {
  title: string
  onClose: () => void
  children: ReactNode
  // The buttons, confirming button last; it should be the dialog's only primary.
  footer?: ReactNode
  // True while sending: Esc does nothing (the buttons are disabled by the caller).
  closeDisabled?: boolean
  // What gets focus back on close. Safari and Firefox don't focus a button on click, so pass it; a ref is read at
  // close time, so a button the action re-rendered still counts. Without it, whatever had focus when it opened.
  opener?: RefObject<HTMLElement | null> | HTMLElement | null
}

// Body children with this attribute stay outside the dialog's `inert`: the toast live region, so a toast shown just
// as a dialog closes is still announced.
export const OUTSIDE_MODAL_ATTRIBUTE = 'data-outside-modal'

function resolveOpener(opener: DialogProps['opener']): HTMLElement | null {
  if (!opener) return null
  return opener instanceof HTMLElement ? opener : opener.current
}

// The opener is gone (the action removed it): the page's h1, else main, made focusable without joining the Tab order.
function focusFallback() {
  const target = document.querySelector<HTMLElement>('h1') ?? document.querySelector<HTMLElement>('main')
  if (!target) return
  if (!target.hasAttribute('tabindex')) target.setAttribute('tabindex', '-1')
  target.focus()
}

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

// A modal dialog (design: Dialogs). Mount it to open and unmount it to close. jsdom has no showModal, so this is a
// small focus trap with `inert` on everything behind it rather than a native <dialog>: focus starts on the title,
// Tab stays inside, Esc closes, and focus returns to `opener` (or the page's h1 when it's gone). Full screen below --bp-tablet.
export function Dialog({ title, onClose, children, footer, closeDisabled = false, opener }: DialogProps) {
  const titleId = useId()
  const titleRef = useRef<HTMLHeadingElement>(null)
  const panelRef = useRef<HTMLDivElement>(null)
  const [host] = useState(() => document.createElement('div'))
  const openerRef = useRef(opener)
  useLayoutEffect(() => {
    openerRef.current = opener
  })

  useLayoutEffect(() => {
    const focusedAtOpen = document.activeElement instanceof HTMLElement ? document.activeElement : null
    document.body.appendChild(host)
    const behind = [...document.body.children].filter(
      (element) =>
        element !== host && !element.hasAttribute('inert') && !element.hasAttribute(OUTSIDE_MODAL_ATTRIBUTE),
    )
    // The attribute rather than the property: jsdom doesn't reflect `inert`, browsers treat both the same.
    behind.forEach((element) => element.setAttribute('inert', ''))
    return () => {
      behind.forEach((element) => element.removeAttribute('inert'))
      host.remove()
      const target = openerRef.current === undefined ? focusedAtOpen : resolveOpener(openerRef.current)
      if (target?.isConnected) target.focus()
      else focusFallback()
      // The same commit can remove the opener after this cleanup (React runs a parent's deletions before its
      // children's), dropping focus to <body>: check again once the commit is done, without taking focus that
      // something else has claimed since.
      queueMicrotask(() => {
        const dropped = document.activeElement === null || document.activeElement === document.body
        if (dropped && !target?.isConnected) focusFallback()
      })
    }
  }, [host])

  useEffect(() => {
    titleRef.current?.focus()
  }, [])

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Escape') {
      event.stopPropagation()
      if (!closeDisabled) onClose()
      return
    }
    if (event.key !== 'Tab' || !panelRef.current) return
    const focusable = [...panelRef.current.querySelectorAll<HTMLElement>(FOCUSABLE)]
    if (focusable.length === 0) {
      event.preventDefault()
      return
    }
    const first = focusable[0]
    const last = focusable[focusable.length - 1]
    const active = document.activeElement
    const outside = !focusable.includes(active as HTMLElement)
    if (event.shiftKey && (active === first || outside)) {
      event.preventDefault()
      last.focus()
    } else if (!event.shiftKey && (active === last || (outside && active !== titleRef.current))) {
      event.preventDefault()
      first.focus()
    }
  }

  return createPortal(
    <div className={styles.backdrop}>
      <div
        ref={panelRef}
        className={styles.dialog}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onKeyDown={handleKeyDown}
      >
        <h2 id={titleId} ref={titleRef} className={styles.title} tabIndex={-1}>
          {title}
        </h2>
        <div className={styles.body}>{children}</div>
        {footer && <div className={styles.footer}>{footer}</div>}
      </div>
    </div>,
    host,
  )
}
