import { render, screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import HealthPage from './HealthPage'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

const healthy = {
  status: 'ok',
  database: 'ok',
  extensions: { postgis: '3.4', vector: '0.7' },
  queue: { pending: 0, processing: 1, done: 12, failed: 2 },
}

describe('HealthPage', () => {
  it('shows a loading state while the request is in flight', () => {
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(new Promise(() => {})))
    render(<HealthPage />)

    expect(screen.getByRole('status')).toHaveTextContent(/checking/i)
  })

  it('calls the health endpoint', () => {
    const fetchMock = vi.fn().mockReturnValue(new Promise(() => {}))
    vi.stubGlobal('fetch', fetchMock)
    render(<HealthPage />)

    expect(fetchMock).toHaveBeenCalledWith('/api/v1/health', expect.anything())
  })

  it('shows the status, database, extension versions and queue counts on success', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(healthy)))
    render(<HealthPage />)

    expect(await screen.findByText('ok', { selector: '[data-testid="overall-status"]' })).toBeInTheDocument()
    expect(screen.getByTestId('database-status')).toHaveTextContent('ok')

    const extensions = screen.getByRole('list', { name: /extensions/i })
    expect(within(extensions).getByText('postgis')).toBeInTheDocument()
    expect(within(extensions).getByText('3.4')).toBeInTheDocument()
    expect(within(extensions).getByText('vector')).toBeInTheDocument()
    expect(within(extensions).getByText('0.7')).toBeInTheDocument()

    const queue = screen.getByRole('list', { name: /queue/i })
    expect(within(queue).getByText('Pending').nextSibling).toHaveTextContent('0')
    expect(within(queue).getByText('Processing').nextSibling).toHaveTextContent('1')
    expect(within(queue).getByText('Done').nextSibling).toHaveTextContent('12')
    expect(within(queue).getByText('Failed').nextSibling).toHaveTextContent('2')
  })

  it("shows the backend's error message when the request fails", async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          jsonResponse({ error: { code: 'INTERNAL', message: 'Database pool exhausted', status: 500, details: [] } }, 500),
        ),
    )
    render(<HealthPage />)

    expect(await screen.findByRole('alert')).toHaveTextContent('Database pool exhausted')
  })

  it('shows a degraded 503 result instead of an error, naming the failing part', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        jsonResponse(
          { status: 'degraded', database: 'ok', extensions: { postgis: '3.4', vector: 'missing' }, queue: healthy.queue },
          503,
        ),
      ),
    )
    render(<HealthPage />)

    expect(await screen.findByTestId('overall-status')).toHaveTextContent('degraded')
    expect(screen.getByText('missing')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('does not crash when fields are missing', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({ status: 'ok' })))
    render(<HealthPage />)

    expect(await screen.findByTestId('overall-status')).toHaveTextContent('ok')
    expect(screen.getByTestId('database-status')).toHaveTextContent('unknown')
    expect(screen.getByText(/no extensions reported/i)).toBeInTheDocument()
    expect(within(screen.getByRole('list', { name: /queue/i })).getByText('Done').nextSibling).toHaveTextContent('0')
  })
})
