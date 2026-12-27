import { useCallback, useSyncExternalStore } from 'react'

// Below --bp-tablet (768 px; CSS variables can't be used in a media query, so the literal width).
export const NARROW_QUERY = '(max-width: 767px)'

function mediaQuery(query: string): MediaQueryList | undefined {
  return typeof window !== 'undefined' && typeof window.matchMedia === 'function' ? window.matchMedia(query) : undefined
}

// For layout that changes structure (an accordion instead of a panel), which CSS alone can't do.
export function useMediaQuery(query: string): boolean {
  const subscribe = useCallback(
    (onChange: () => void) => {
      const list = mediaQuery(query)
      list?.addEventListener('change', onChange)
      return () => list?.removeEventListener('change', onChange)
    },
    [query],
  )
  return useSyncExternalStore(subscribe, () => mediaQuery(query)?.matches ?? false, () => false)
}
