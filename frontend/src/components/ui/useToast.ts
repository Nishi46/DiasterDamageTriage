import { createContext, useContext } from 'react'

export interface ToastInput {
  message: string
  // A toast with a link stays until dismissed; the same link must also exist in the page (design: Toasts).
  link?: { to: string; label: string; ariaLabel?: string }
}

export interface ToastApi {
  show: (toast: ToastInput) => void
}

export const ToastContext = createContext<ToastApi | null>(null)

export function useToast(): ToastApi {
  const api = useContext(ToastContext)
  if (!api) throw new Error('useToast needs a ToastProvider')
  return api
}
