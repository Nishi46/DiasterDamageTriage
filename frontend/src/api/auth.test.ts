import { afterEach, describe, expect, it, vi } from 'vitest'
import { login, logout } from './auth'

function noContent(): Response {
  return new Response(null, { status: 204 })
}

afterEach(() => {
  vi.unstubAllGlobals()
})

// The backend's CSRF guard answers 415 unless these POSTs carry application/json.
describe('auth client', () => {
  it('signs out with a JSON POST', async () => {
    const fetchMock = vi.fn().mockResolvedValue(noContent())
    vi.stubGlobal('fetch', fetchMock)

    await logout()

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/v1/auth/logout')
    expect(init.method).toBe('POST')
    expect(new Headers(init.headers).get('Content-Type')).toBe('application/json')
  })

  it('signs in with a JSON POST', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ display_name: 'Sam', expires_at: '2026-12-24T12:00:00Z' }), { status: 200 }),
    )
    vi.stubGlobal('fetch', fetchMock)

    await login({ password: 'pw', displayName: 'Sam' })

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(new Headers(init.headers).get('Content-Type')).toBe('application/json')
  })
})
