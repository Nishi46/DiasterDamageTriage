import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { CreateReportOptions, ReportInput, ReportReceipt } from '../../../api/reports'
import { ApiError } from '../../../lib/api'
import { useSubmitReport, type UseSubmitReportOptions } from './useSubmitReport'

const RECEIPT: ReportReceipt = {
  reportId: 'r-1',
  clientSubmissionId: 'id-1',
  status: 'received',
  locationSource: 'none',
  createdAt: '2026-12-22T22:31:02Z',
}

function build(id: string): ReportInput {
  return { clientSubmissionId: id, text: 'Tree down', location: { kind: 'none' }, submittedAt: '2026-12-22T22:31:00Z' }
}

function setup(responses: Array<ReportReceipt | Error>, overrides: Partial<UseSubmitReportOptions> = {}) {
  const ids: string[] = []
  const send = vi.fn(async (input: ReportInput, options: CreateReportOptions) => {
    ids.push(input.clientSubmissionId)
    options.onProgress?.(0.6)
    const next = responses.shift()
    if (!next || next instanceof Error) throw next ?? new ApiError('offline', 0)
    return next
  })
  let n = 0
  const createId = vi.fn(() => `id-${++n}`)
  const sleep = vi.fn(async () => undefined)
  const hook = renderHook(() => useSubmitReport({ send, sleep, createId, ...overrides }))
  return { hook, send, ids, createId, sleep }
}

const offline = () => new ApiError('offline', 0)

afterEach(() => {
  vi.useRealTimers()
})

describe('useSubmitReport', () => {
  it('starts idle with no submission id', () => {
    const { hook } = setup([])
    expect(hook.result.current.phase).toEqual({ kind: 'idle' })
    expect(hook.result.current.clientSubmissionId).toBeNull()
  })

  it('creates the id on the first tap and reports sent with the receipt', async () => {
    const { hook, ids } = setup([RECEIPT])
    await act(() => hook.result.current.submit(build))
    expect(ids).toEqual(['id-1'])
    expect(hook.result.current.phase).toEqual({ kind: 'sent', receipt: RECEIPT })
  })

  it('network fails twice then succeeds: 3 requests with one id', async () => {
    const { hook, ids } = setup([offline(), offline(), RECEIPT])
    await act(() => hook.result.current.submit(build))
    expect(ids).toEqual(['id-1', 'id-1', 'id-1'])
    expect(hook.result.current.phase.kind).toBe('sent')
  })

  it('Try again after a failure reuses the id (idempotent resubmit)', async () => {
    const { hook, ids } = setup([offline(), offline(), offline(), offline(), RECEIPT])
    await act(() => hook.result.current.submit(build))
    expect(hook.result.current.phase).toEqual({ kind: 'failed', outcome: { kind: 'networkFailed' } })
    await act(() => hook.result.current.submit(build))
    expect(new Set(ids)).toEqual(new Set(['id-1']))
    expect(ids).toHaveLength(5)
    expect(hook.result.current.phase.kind).toBe('sent')
  })

  it('reset() makes a new id for the next report', async () => {
    const { hook, ids } = setup([RECEIPT, { ...RECEIPT, reportId: 'r-2' }])
    await act(() => hook.result.current.submit(build))
    act(() => hook.result.current.reset())
    expect(hook.result.current.phase).toEqual({ kind: 'idle' })
    await act(() => hook.result.current.submit(build))
    expect(ids).toEqual(['id-1', 'id-2'])
  })

  it('shows retrying n of 3 and the upload progress while sending', async () => {
    let release: () => void = () => undefined
    const sleep = vi.fn(() => new Promise<void>((resolve) => (release = resolve)))
    const { hook } = setup([offline(), RECEIPT], { sleep })
    let done: Promise<unknown> = Promise.resolve()
    act(() => {
      done = hook.result.current.submit(build)
    })
    await vi.waitFor(() => expect(hook.result.current.phase).toEqual({ kind: 'retrying', retry: 1, of: 3 }))
    expect(hook.result.current.progress).toBe(0.6)
    await act(async () => {
      release()
      await done
    })
    expect(hook.result.current.phase.kind).toBe('sent')
  })

  it('counts down a rate-limit wait once a second', async () => {
    vi.useFakeTimers()
    const { hook } = setup([new ApiError('slow', 429, { retryAfterS: 3 }), RECEIPT], {
      sleep: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
    })
    let done: Promise<unknown> = Promise.resolve()
    await act(async () => {
      done = hook.result.current.submit(build)
    })
    expect(hook.result.current.phase).toEqual({ kind: 'waitingRateLimit', seconds: 3, secondsLeft: 3 })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000)
    })
    expect(hook.result.current.phase).toEqual({ kind: 'waitingRateLimit', seconds: 3, secondsLeft: 2 })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000)
      await done
    })
    expect(hook.result.current.phase.kind).toBe('sent')
  })

  it('a second tap while sending is ignored', async () => {
    let resolveSend: (value: ReportReceipt) => void = () => undefined
    const send = vi.fn(() => new Promise<ReportReceipt>((resolve) => (resolveSend = resolve)))
    const { hook } = setup([], { send })
    let first: Promise<unknown> = Promise.resolve()
    act(() => {
      first = hook.result.current.submit(build)
    })
    await act(() => hook.result.current.submit(build))
    expect(send).toHaveBeenCalledTimes(1)
    await act(async () => {
      resolveSend(RECEIPT)
      await first
    })
  })

  it('a rejection is kept as the failed outcome and returned from submit', async () => {
    const { hook } = setup([new ApiError('Outside', 422, { code: 'OUTSIDE_SERVICE_AREA' })])
    let returned: unknown
    await act(async () => {
      returned = await hook.result.current.submit(build)
    })
    expect(returned).toMatchObject({ kind: 'failed', outcome: { kind: 'rejected' } })
    expect(hook.result.current.phase).toMatchObject({ kind: 'failed', outcome: { kind: 'rejected', code: 'OUTSIDE_SERVICE_AREA' } })
  })
})
