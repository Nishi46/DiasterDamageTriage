import { describe, expect, it, vi } from 'vitest'
import { ApiError } from '../../../lib/api'
import { RETRY_DELAYS_MS, submitWithRetry, type SubmitEvent } from './submit'

const network = () => new ApiError('offline', 0)
const serverError = (status = 503) => new ApiError('down', status)
const rateLimited = (retryAfterS?: number) => new ApiError('slow down', 429, { code: 'RATE_LIMITED', retryAfterS })

function harness(results: Array<unknown | Error>) {
  const send = vi.fn(async () => {
    const next = results.shift()
    // jsdom's DOMException isn't an Error subclass.
    if (next instanceof Error || next instanceof DOMException) throw next
    return next
  })
  const sleep = vi.fn<(ms: number) => Promise<void>>(async () => undefined)
  const events: SubmitEvent[] = []
  return { send, sleep, events, onEvent: (event: SubmitEvent) => events.push(event) }
}

describe('submitWithRetry', () => {
  it('fails twice then succeeds: exactly 3 sends', async () => {
    const h = harness([network(), network(), { reportId: 'r-1' }])
    const outcome = await submitWithRetry(h.send, { sleep: h.sleep, onEvent: h.onEvent })
    expect(outcome).toEqual({ kind: 'sent', value: { reportId: 'r-1' } })
    expect(h.send).toHaveBeenCalledTimes(3)
    expect(h.sleep.mock.calls.map(([ms]) => ms)).toEqual([2000, 5000])
    expect(h.events.filter((e) => e.type === 'retrying')).toEqual([
      { type: 'retrying', retry: 1, of: 3 },
      { type: 'retrying', retry: 2, of: 3 },
    ])
  })

  it('gives up with networkFailed after 4 sends, waiting 2, 5 and 10 s', async () => {
    const h = harness([network(), network(), network(), network(), { reportId: 'never' }])
    const outcome = await submitWithRetry(h.send, { sleep: h.sleep, onEvent: h.onEvent })
    expect(outcome).toEqual({ kind: 'networkFailed' })
    expect(h.send).toHaveBeenCalledTimes(4)
    expect(h.sleep.mock.calls.map(([ms]) => ms)).toEqual([...RETRY_DELAYS_MS])
    expect(RETRY_DELAYS_MS).toEqual([2000, 5000, 10000])
  })

  it('retries a 503', async () => {
    const h = harness([serverError(503), { ok: true }])
    expect(await submitWithRetry(h.send, { sleep: h.sleep })).toEqual({ kind: 'sent', value: { ok: true } })
    expect(h.send).toHaveBeenCalledTimes(2)
  })

  it('never retries a 422 and returns its code, message and details', async () => {
    const error = new ApiError('Bad text', 422, { code: 'VALIDATION_ERROR', details: [{ field: 'text', message: 'Too long' }] })
    const h = harness([error])
    const outcome = await submitWithRetry(h.send, { sleep: h.sleep })
    expect(outcome).toEqual({
      kind: 'rejected',
      status: 422,
      code: 'VALIDATION_ERROR',
      message: 'Bad text',
      details: [{ field: 'text', message: 'Too long' }],
    })
    expect(h.send).toHaveBeenCalledTimes(1)
  })

  it('429 with a 40 s wait: counts down, waits 40 s, sends again without using a retry', async () => {
    const h = harness([rateLimited(40), network(), { ok: true }])
    const outcome = await submitWithRetry(h.send, { sleep: h.sleep, onEvent: h.onEvent })
    expect(outcome.kind).toBe('sent')
    expect(h.sleep.mock.calls.map(([ms]) => ms)).toEqual([40000, 2000])
    expect(h.events).toContainEqual({ type: 'rateLimitWait', seconds: 40 })
    // The network failure after the wait is the first retry, not the second.
    expect(h.events).toContainEqual({ type: 'retrying', retry: 1, of: 3 })
  })

  it('429 with a 120 s wait returns rateLimited with the wait', async () => {
    const h = harness([rateLimited(120)])
    expect(await submitWithRetry(h.send, { sleep: h.sleep })).toEqual({ kind: 'rateLimited', retryAfterS: 120 })
    expect(h.sleep).not.toHaveBeenCalled()
  })

  it('stops waiting out repeated 429s after a few rounds', async () => {
    const h = harness([rateLimited(10), rateLimited(10), rateLimited(10), rateLimited(10), { ok: true }])
    expect(await submitWithRetry(h.send, { sleep: h.sleep })).toEqual({ kind: 'rateLimited', retryAfterS: 10 })
    expect(h.send).toHaveBeenCalledTimes(4)
  })

  it('401 PASSCODE_INVALID → passcodeInvalid', async () => {
    const h = harness([new ApiError('Wrong code', 401, { code: 'PASSCODE_INVALID' })])
    expect(await submitWithRetry(h.send, { sleep: h.sleep })).toEqual({ kind: 'passcodeInvalid' })
  })

  it('emits an attempt event before every send', async () => {
    const h = harness([network(), { ok: true }])
    await submitWithRetry(h.send, { sleep: h.sleep, onEvent: h.onEvent })
    expect(h.events.filter((e) => e.type === 'attempt')).toEqual([
      { type: 'attempt', number: 1 },
      { type: 'attempt', number: 2 },
    ])
  })

  it('rethrows errors that are not API errors (for example an abort)', async () => {
    const abort = new DOMException('aborted', 'AbortError')
    const h = harness([abort])
    await expect(submitWithRetry(h.send, { sleep: h.sleep })).rejects.toBe(abort)
  })
})
