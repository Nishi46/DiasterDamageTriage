import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AppConfigProvider, CONFIG_SLOW_MS, CONFIG_TIMEOUT_MS, useAppConfig } from './AppConfigProvider'

const wire = {
  town_name: 'Pleasanton',
  town_bbox: [-121.95, 37.61, -121.8, 37.71],
  town_center: [-121.8747, 37.6624],
}

function ok(): Response {
  return new Response(JSON.stringify(wire), { status: 200 })
}

function Probe() {
  const state = useAppConfig()
  return (
    <div>
      <p data-testid="status">{state.status}</p>
      {state.status === 'ready' && <p data-testid="town">{state.config.townName}</p>}
      {state.status === 'ready' && <p data-testid="passcode">{String(state.config.passcodeRequired)}</p>}
      <button type="button" onClick={state.retry}>
        retry
      </button>
    </div>
  )
}

function renderProvider() {
  return render(
    <AppConfigProvider>
      <Probe />
    </AppConfigProvider>,
  )
}

async function flush() {
  await act(async () => {
    await Promise.resolve()
  })
}

describe('AppConfigProvider', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('goes from loading to ready, with missing optional fields falling back safely', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ok()))
    renderProvider()

    expect(screen.getByTestId('status')).toHaveTextContent('loading')
    await flush()
    expect(screen.getByTestId('status')).toHaveTextContent('ready')
    expect(screen.getByTestId('town')).toHaveTextContent('Pleasanton')
    expect(screen.getByTestId('passcode')).toHaveTextContent('false')
  })

  it('becomes slow at 8 s and failed at 60 s, aborting the request', async () => {
    let signal: AbortSignal | undefined
    vi.stubGlobal(
      'fetch',
      vi.fn((_url: string, init: RequestInit) => {
        signal = init.signal ?? undefined
        return new Promise(() => {})
      }),
    )
    renderProvider()

    act(() => vi.advanceTimersByTime(CONFIG_SLOW_MS - 1))
    expect(screen.getByTestId('status')).toHaveTextContent('loading')
    act(() => vi.advanceTimersByTime(1))
    expect(screen.getByTestId('status')).toHaveTextContent('slow')

    act(() => vi.advanceTimersByTime(CONFIG_TIMEOUT_MS - CONFIG_SLOW_MS))
    await flush()
    expect(screen.getByTestId('status')).toHaveTextContent('failed')
    expect(signal?.aborted).toBe(true)
  })

  it('fails on a 500, and retry goes back through loading to ready', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ error: { message: 'boom' } }), { status: 500 }))
      .mockResolvedValueOnce(ok())
    vi.stubGlobal('fetch', fetchMock)
    renderProvider()

    await flush()
    expect(screen.getByTestId('status')).toHaveTextContent('failed')

    act(() => screen.getByRole('button', { name: 'retry' }).click())
    expect(screen.getByTestId('status')).toHaveTextContent('loading')
    await flush()
    expect(screen.getByTestId('status')).toHaveTextContent('ready')
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('fails when the network is down', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    renderProvider()

    await flush()
    expect(screen.getByTestId('status')).toHaveTextContent('failed')
  })

  it('does not time out after it is ready', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ok()))
    renderProvider()
    await flush()

    act(() => vi.advanceTimersByTime(CONFIG_TIMEOUT_MS * 2))
    expect(screen.getByTestId('status')).toHaveTextContent('ready')
  })
})

describe('useAppConfig', () => {
  it('throws outside the provider', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    expect(() => render(<Probe />)).toThrow(/AppConfigProvider/)
  })
})
