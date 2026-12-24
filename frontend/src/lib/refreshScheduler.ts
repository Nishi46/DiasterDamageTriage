export interface RefreshSchedulerOptions {
  intervalMs: number
  onFlush: (ids: ReadonlySet<string>) => void
}

export interface RefreshScheduler {
  add: (id: string) => void
  dispose: () => void
}

// Collects changed incident ids and hands them over at most once per interval (spec: REFRESH_DEBOUNCE_MS).
// The first id starts the timer and later ids join that batch, so nothing waits longer than one interval and a
// steady flow of events still flushes every interval instead of being postponed forever.
export function createRefreshScheduler({ intervalMs, onFlush }: RefreshSchedulerOptions): RefreshScheduler {
  let pending = new Set<string>()
  let timer: ReturnType<typeof setTimeout> | null = null
  let disposed = false

  const flush = () => {
    timer = null
    const ids = pending
    pending = new Set()
    if (ids.size > 0) onFlush(ids)
  }

  return {
    add: (id) => {
      if (disposed) return
      pending.add(id)
      if (timer === null) timer = setTimeout(flush, intervalMs)
    },
    dispose: () => {
      disposed = true
      if (timer !== null) clearTimeout(timer)
      timer = null
      pending.clear()
    },
  }
}
