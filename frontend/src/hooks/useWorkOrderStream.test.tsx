import { QueryClientProvider } from '@tanstack/react-query'
import { renderHook } from '@testing-library/react'
import type { ReactNode } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { testQueryClient } from '../test/dispatchHarness'
import type { IncidentStreamOptions } from './useIncidentStream'
import { workOrderKey } from './useWorkOrder'
import { useWorkOrderStream } from './useWorkOrderStream'

const captured: { onChange?: IncidentStreamOptions['onChange'] } = {}
const STREAM = { state: 'live' as const, queueStats: null, reconnect: vi.fn() }

vi.mock('./useIncidentStream', () => ({
  useIncidentStream: (options: IncidentStreamOptions) => {
    captured.onChange = options.onChange
    return STREAM
  },
}))

function setup(incidentId: string | null) {
  const client = testQueryClient()
  const invalidate = vi.spyOn(client, 'invalidateQueries')
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  const hook = renderHook(() => useWorkOrderStream('w1', incidentId), { wrapper })
  return { ...hook, invalidate }
}

describe('useWorkOrderStream', () => {
  it('returns the stream for the header', () => {
    const { result } = setup('inc-1')
    expect(result.current).toBe(STREAM)
  })

  it("invalidates the order once when its incident changes", () => {
    const { invalidate } = setup('inc-1')
    captured.onChange?.(new Set(['inc-1', 'inc-2']))
    expect(invalidate).toHaveBeenCalledTimes(1)
    expect(invalidate).toHaveBeenCalledWith({ queryKey: workOrderKey('w1') })
  })

  it('ignores changes to other incidents', () => {
    const { invalidate } = setup('inc-1')
    captured.onChange?.(new Set(['inc-2']))
    expect(invalidate).not.toHaveBeenCalled()
  })

  it("invalidates after a reconnect ('all')", () => {
    const { invalidate } = setup('inc-1')
    captured.onChange?.('all')
    expect(invalidate).toHaveBeenCalledWith({ queryKey: workOrderKey('w1') })
  })

  it('does nothing before the order (and so its incident) is known', () => {
    const { invalidate } = setup(null)
    captured.onChange?.(new Set(['inc-1']))
    expect(invalidate).not.toHaveBeenCalled()
  })
})
