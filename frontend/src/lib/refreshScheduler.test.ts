import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createRefreshScheduler } from './refreshScheduler'

beforeEach(() => {
  vi.useFakeTimers()
})

afterEach(() => {
  vi.useRealTimers()
})

function setup() {
  const flushes: { at: number; ids: string[] }[] = []
  const scheduler = createRefreshScheduler({
    intervalMs: 1000,
    onFlush: (ids) => flushes.push({ at: Date.now(), ids: [...ids].sort() }),
  })
  return { scheduler, flushes, start: Date.now() }
}

describe('createRefreshScheduler', () => {
  it('20 events inside one second cause exactly one flush with all 20 ids', async () => {
    const { scheduler, flushes } = setup()

    for (let i = 0; i < 20; i += 1) {
      scheduler.add(`inc-${String(i).padStart(2, '0')}`)
      await vi.advanceTimersByTimeAsync(45)
    }
    await vi.advanceTimersByTimeAsync(5_000)

    expect(flushes).toHaveLength(1)
    expect(flushes[0].ids).toHaveLength(20)
  })

  it('the same id twice in a window is flushed once', async () => {
    const { scheduler, flushes } = setup()

    scheduler.add('a')
    scheduler.add('a')
    scheduler.add('b')
    await vi.advanceTimersByTimeAsync(1_000)

    expect(flushes).toEqual([{ at: expect.any(Number), ids: ['a', 'b'] }])
  })

  it('events every 100 ms for 5 s flush once a second (5 times), never starving', async () => {
    const { scheduler, flushes, start } = setup()
    const arrivals = new Map<string, number>()

    for (let i = 0; i < 50; i += 1) {
      const id = `inc-${i}`
      arrivals.set(id, Date.now())
      scheduler.add(id)
      await vi.advanceTimersByTimeAsync(100)
    }

    expect(Date.now() - start).toBe(5_000)
    expect(flushes).toHaveLength(5)
    // Every event is flushed within one interval of arriving.
    const flushedAt = new Map(flushes.flatMap((flush) => flush.ids.map((id) => [id, flush.at] as const)))
    expect(flushedAt.size).toBe(50)
    for (const [id, arrivedAt] of arrivals) {
      expect((flushedAt.get(id) ?? Infinity) - arrivedAt).toBeLessThanOrEqual(1_000)
    }
  })

  it('dispose() cancels a pending flush and ignores later events', async () => {
    const { scheduler, flushes } = setup()

    scheduler.add('a')
    scheduler.dispose()
    scheduler.add('b')
    await vi.advanceTimersByTimeAsync(5_000)

    expect(flushes).toHaveLength(0)
  })
})
