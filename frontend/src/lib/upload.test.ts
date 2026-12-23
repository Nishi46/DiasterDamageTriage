import { beforeEach, describe, expect, it, vi } from 'vitest'
import { installFakeXhr, lastXhr } from '../test/fakeXhr'
import { ApiError, DEFAULT_ERROR_MESSAGE, isAbortError, isNetworkError } from './api'
import { uploadMultipart } from './upload'

function form(): FormData {
  const data = new FormData()
  data.append('client_submission_id', 'abc')
  return data
}

describe('uploadMultipart', () => {
  beforeEach(() => {
    installFakeXhr()
  })

  it('POSTs the form data with headers and credentials', () => {
    const data = form()
    void uploadMultipart('/api/v1/reports', data, { headers: { 'X-Intake-Passcode': 'p' } })

    const xhr = lastXhr()
    expect(xhr.method).toBe('POST')
    expect(xhr.url).toBe('/api/v1/reports')
    expect(xhr.body).toBe(data)
    expect(xhr.requestHeaders['X-Intake-Passcode']).toBe('p')
    expect(xhr.requestHeaders.Accept).toBe('application/json')
    // The browser sets the multipart boundary itself.
    expect(xhr.requestHeaders['Content-Type']).toBeUndefined()
    expect(xhr.withCredentials).toBe(false)
  })

  it('reports upload progress as a fraction from 0 to 1', () => {
    const onProgress = vi.fn()
    void uploadMultipart('/u', form(), { onProgress })

    lastXhr().progress(25, 100)
    lastXhr().progress(5, 0, false)
    lastXhr().progress(100, 100)

    expect(onProgress.mock.calls).toEqual([[0.25], [1]])
  })

  it('resolves with the camelCase body on 201', async () => {
    const promise = uploadMultipart<{ reportId: string; receivedAt: string }>('/u', form())
    lastXhr().respond(201, { report_id: 'r1', received_at: '2026-12-22T10:00:00Z' })

    await expect(promise).resolves.toEqual({ reportId: 'r1', receivedAt: '2026-12-22T10:00:00Z' })
  })

  it('rejects a 4xx with the backend message, code, details and retryAfterS', async () => {
    const promise = uploadMultipart('/u', form())
    lastXhr().respond(
      429,
      { error: { code: 'RATE_LIMITED', message: 'Too many reports', status: 429, details: [{ field: 'photo', message: 'x' }] } },
      { 'Retry-After': '30' },
    )

    const error = (await promise.catch((e: unknown) => e)) as ApiError
    expect(error).toBeInstanceOf(ApiError)
    expect(error.status).toBe(429)
    expect(error.message).toBe('Too many reports')
    expect(error.code).toBe('RATE_LIMITED')
    expect(error.details).toEqual([{ field: 'photo', message: 'x' }])
    expect(error.retryAfterS).toBe(30)
  })

  it('falls back to the default message for a non-JSON error body', async () => {
    const promise = uploadMultipart('/u', form())
    lastXhr().respond(502, 'Bad Gateway')

    await expect(promise).rejects.toMatchObject({ status: 502, message: DEFAULT_ERROR_MESSAGE })
  })

  it('rejects with status 0 on a network error or timeout', async () => {
    const network = uploadMultipart('/u', form())
    lastXhr().failNetwork()
    expect(isNetworkError(await network.catch((e: unknown) => e))).toBe(true)

    const timeout = uploadMultipart('/u', form())
    lastXhr().failTimeout()
    expect(isNetworkError(await timeout.catch((e: unknown) => e))).toBe(true)
  })

  it('aborts the request when the signal fires, rejecting with an AbortError', async () => {
    const controller = new AbortController()
    const promise = uploadMultipart('/u', form(), { signal: controller.signal })
    controller.abort()

    const error = await promise.catch((e: unknown) => e)
    expect(lastXhr().aborted).toBe(true)
    expect(isAbortError(error)).toBe(true)
    expect(error).not.toBeInstanceOf(ApiError)
  })

  it('rejects at once without sending when the signal is already aborted', async () => {
    const controller = new AbortController()
    controller.abort()

    const error = await uploadMultipart('/u', form(), { signal: controller.signal }).catch((e: unknown) => e)
    expect(isAbortError(error)).toBe(true)
    expect(lastXhr().body).toBeNull()
  })
})
