import { afterEach, describe, expect, it, vi } from 'vitest'
import { fallbackStyle, loadStyle } from './loadStyle'

const URL = 'https://tiles.example/styles/positron'

afterEach(() => {
  vi.useRealTimers()
  document.documentElement.style.removeProperty('--color-surface-sunken')
})

describe('loadStyle', () => {
  it('returns the fetched style when the host answers', async () => {
    const style = { version: 8, sources: { openmaptiles: {} }, layers: [] }
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(style), { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)

    await expect(loadStyle(URL)).resolves.toEqual({ style, tilesAvailable: true })
    expect(fetchMock.mock.calls[0][0]).toBe(URL)
  })

  it('falls back on a network error', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    await expect(loadStyle(URL)).resolves.toEqual({ style: fallbackStyle(), tilesAvailable: false })
  })

  it('falls back on a non-200 answer or a body that is not a style', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('nope', { status: 503 })))
    await expect(loadStyle(URL)).resolves.toMatchObject({ tilesAvailable: false })

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('<html>', { status: 200 })))
    await expect(loadStyle(URL)).resolves.toMatchObject({ tilesAvailable: false })
  })

  it('falls back after the timeout and aborts the request', async () => {
    vi.useFakeTimers()
    let signal: AbortSignal | undefined
    vi.stubGlobal(
      'fetch',
      vi.fn((_url: string, init: RequestInit) => {
        signal = init.signal ?? undefined
        return new Promise((_resolve, reject) => {
          signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')))
        })
      }),
    )

    const pending = loadStyle(URL, { timeoutMs: 5000 })
    await vi.advanceTimersByTimeAsync(5000)

    await expect(pending).resolves.toEqual({ style: fallbackStyle(), tilesAvailable: false })
    expect(signal?.aborted).toBe(true)
  })

  it('draws the fallback on the sunken surface token with no outside sources', () => {
    document.documentElement.style.setProperty('--color-surface-sunken', '#123456')
    const style = fallbackStyle()
    expect(style.sources).toEqual({})
    expect(style.layers[0]).toMatchObject({ type: 'background', paint: { 'background-color': '#123456' } })
  })
})
