import { render, screen } from '@testing-library/react'
import { RouterProvider, createMemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { routes } from './router'

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  render(<RouterProvider router={router} />)
  return router
}

function configResponse(): Response {
  return new Response(
    JSON.stringify({ town_name: 'Pleasanton', town_bbox: [-121.95, 37.61, -121.8, 37.71], town_center: [-121.8747, 37.6624] }),
    { status: 200 },
  )
}

describe('router', () => {
  it('redirects / to /report', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(configResponse()))
    const router = renderAt('/')

    expect(await screen.findByRole('heading', { name: 'Report storm damage' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/report')
  })

  it('/report shows the start-up line, then the page with the town in the chrome', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(configResponse()))
    renderAt('/report')

    expect(await screen.findByRole('heading', { name: 'Report storm damage' })).toBeInTheDocument()
    expect(screen.getByRole('banner')).toHaveTextContent('Storm Damage Reports · Pleasanton')
    expect(screen.getByRole('contentinfo')).toHaveTextContent(
      'Portfolio prototype · not operated by Pleasanton · reports are not monitored',
    )
  })

  it('/report shows the failed start-up state when the config cannot load', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    renderAt('/report')

    expect(await screen.findByRole('button', { name: 'Try again' })).toBeInTheDocument()
    expect(screen.getByRole('banner').textContent).toBe('Storm Damage Reports')
  })

  it('mounts the dispatcher routes under /dispatch/* (login without a session)', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) =>
        url === '/api/v1/config'
          ? configResponse()
          : new Response(JSON.stringify({ error: { code: 'UNAUTHENTICATED', message: 'Sign in to continue.' } }), {
              status: 401,
            }),
      ),
    )
    const router = renderAt('/dispatch')

    expect(await screen.findByRole('heading', { name: 'Dispatcher sign-in' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/dispatch/login')
  })

  it('mounts the health page at /health', async () => {
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(new Promise(() => {})))
    renderAt('/health')

    expect(await screen.findByRole('heading', { name: 'System health' })).toBeInTheDocument()
  })

  it('renders not-found with a link to /report for an unknown path', async () => {
    renderAt('/nope')

    expect(await screen.findByRole('heading', { name: 'Page not found' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Report storm damage' })).toHaveAttribute('href', '/report')
  })
})
