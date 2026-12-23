import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { getConfig, type AppConfig } from '../../api/config'
import { isAbortError } from '../api'

// The design's start-up timings (screen L): "slow" after 8 s, give up after 60 s.
export const CONFIG_SLOW_MS = 8_000
export const CONFIG_TIMEOUT_MS = 60_000

type Status = 'loading' | 'slow' | 'ready' | 'failed'

export type AppConfigState =
  | { status: 'loading' | 'slow' | 'failed'; config: null; retry: () => void }
  | { status: 'ready'; config: AppConfig; retry: () => void }

const AppConfigContext = createContext<AppConfigState | null>(null)

// Loads GET /api/v1/config once per mount. `retry` starts a fresh request.
export function AppConfigProvider({ children }: { children: ReactNode }) {
  const [attempt, setAttempt] = useState(0)
  const [status, setStatus] = useState<Status>('loading')
  const [config, setConfig] = useState<AppConfig | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    let settled = false
    const settle = (next: Status, value: AppConfig | null = null) => {
      if (settled) return
      settled = true
      clearTimeout(slowTimer)
      clearTimeout(timeoutTimer)
      setConfig(value)
      setStatus(next)
    }

    const slowTimer = setTimeout(() => {
      if (!settled) setStatus('slow')
    }, CONFIG_SLOW_MS)
    const timeoutTimer = setTimeout(() => {
      settle('failed')
      controller.abort()
    }, CONFIG_TIMEOUT_MS)

    getConfig(controller.signal).then(
      (loaded) => settle('ready', loaded),
      (error: unknown) => {
        // An abort from unmounting is not a failure; an abort from the timeout has already settled.
        if (isAbortError(error) && controller.signal.aborted) return
        settle('failed')
      },
    )

    return () => {
      settled = true
      clearTimeout(slowTimer)
      clearTimeout(timeoutTimer)
      controller.abort()
    }
  }, [attempt])

  const retry = useCallback(() => {
    setStatus('loading')
    setConfig(null)
    setAttempt((n) => n + 1)
  }, [])

  const value = useMemo<AppConfigState>(() => {
    if (status === 'ready' && config) return { status, config, retry }
    // 'ready' always comes with a config; the fallback only satisfies the type.
    return { status: status === 'ready' ? 'failed' : status, config: null, retry }
  }, [status, config, retry])

  return <AppConfigContext.Provider value={value}>{children}</AppConfigContext.Provider>
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAppConfig(): AppConfigState {
  const state = useContext(AppConfigContext)
  if (!state) throw new Error('useAppConfig must be used inside <AppConfigProvider>')
  return state
}
