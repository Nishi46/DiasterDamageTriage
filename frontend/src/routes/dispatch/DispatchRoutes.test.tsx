import { QueryObserver } from '@tanstack/react-query'
import { act, render, screen, waitFor } from '@testing-library/react'
import { RouterProvider, createMemoryRouter } from 'react-router'
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import * as authApi from '../../api/auth'
import * as incidentsApi from '../../api/incidents'
import * as workOrderApi from '../../api/workOrder'
import { MapViewFactoryProvider } from '../../components/map/MapViewFactoryContext'
import { INCIDENT_FALLBACK_POLL_MS } from '../../hooks/useIncidentData'
import { sessionKey } from '../../hooks/useSession'
import { ApiError } from '../../lib/api'
import { stubConfigFetch } from '../../test/dispatchHarness'
import { FakeEventSource } from '../../test/fakeEventSource'
import { createFakeMapView, fakeFactory } from '../../test/fakeMapView'
import { makeDetail } from '../../test/incidentDetailFixtures'
import { listPage, makeIncident, toMapPoint } from '../../test/incidentFixtures'
import { makeView } from '../../test/workOrderFixtures'
import { createDispatchQueryClient } from './queryClient'

// If anything on these paths imports MapLibre, this throws and the route fails to render.
vi.mock('maplibre-gl', () => {
  throw new Error('maplibre-gl must not load here')
})

const UNAUTHENTICATED = new ApiError('Sign in to continue.', 401, { code: 'UNAUTHENTICATED' })

async function renderApp(path: string) {
  const { routes } = await import('../../router')
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  // A fake map, so /dispatch renders without MapLibre (which this file forbids).
  render(
    <MapViewFactoryProvider factory={fakeFactory(createFakeMapView())}>
      <RouterProvider router={router} />
    </MapViewFactoryProvider>,
  )
  return router
}

// The router lazy-loads each audience's screens. Load both chunks once before any test, so
// the first test's findBy (1 s) doesn't also pay for a cold transform of every dispatcher
// page on a busy machine.
beforeAll(async () => {
  await import('../../router')
  await import('./DispatchRoutes')
})

beforeEach(() => {
  stubConfigFetch()
  sessionStorage.clear()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('DispatchRoutes', () => {
  it('sends /dispatch without a session to the login screen', async () => {
    vi.spyOn(authApi, 'me').mockRejectedValue(UNAUTHENTICATED)
    const router = await renderApp('/dispatch')

    expect(await screen.findByRole('heading', { name: 'Dispatcher sign-in' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/dispatch/login')
    expect(router.state.location.search).toBe('?next=%2Fdispatch')
  })

  it('serves the login screen without loading MapLibre', async () => {
    await renderApp('/dispatch/login')
    expect(await screen.findByRole('heading', { name: 'Dispatcher sign-in' })).toBeInTheDocument()
  })

  it('shows not-found for dispatcher paths that do not exist yet', async () => {
    vi.spyOn(authApi, 'me').mockResolvedValue({ displayName: 'Sam', expiresAt: '2026-12-23T06:00:00Z' })
    await renderApp('/dispatch/nope')
    expect(await screen.findByRole('heading', { name: 'Page not found' })).toBeInTheDocument()
  })

  // Spec edge case 4, end to end: query cache 401 -> session re-check -> RequireSession -> login with the reason.
  // jsdom has no EventSource, so the stream is offline and the queries fall back to polling.
  it('sends a dispatcher whose session expires during a refetch to login, keeping the view', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const incident = makeIncident({ id: 'a', summary: 'Oak on Main St.', centroid: { lat: 37.66, lon: -121.87 } })
    const me = vi
      .spyOn(authApi, 'me')
      .mockResolvedValueOnce({ displayName: 'Sam', expiresAt: '2026-12-23T06:00:00Z' })
      .mockRejectedValue(UNAUTHENTICATED)
    const list = vi.spyOn(incidentsApi, 'listIncidents').mockResolvedValueOnce(listPage([incident]))
    vi.spyOn(incidentsApi, 'mapIncidents').mockResolvedValue({ items: [toMapPoint(incident)], truncated: false })
    const router = await renderApp('/dispatch?type=flooding')
    expect(await screen.findByText('Oak on Main St.')).toBeInTheDocument()

    list.mockRejectedValue(UNAUTHENTICATED)
    await act(() => vi.advanceTimersByTimeAsync(INCIDENT_FALLBACK_POLL_MS))

    expect(await screen.findByRole('heading', { name: 'Dispatcher sign-in' })).toBeInTheDocument()
    expect(me).toHaveBeenCalledTimes(2)
    expect(router.state.location.pathname).toBe('/dispatch/login')
    const params = new URLSearchParams(router.state.location.search)
    expect(params.get('next')).toBe('/dispatch?type=flooding')
    expect(params.get('reason')).toBe('expired')
    expect(screen.getByText('Your session ended. Sign in again to go back to the map.')).toBeInTheDocument()
  })

  it('sends a dispatcher whose stream finds the session gone to login, keeping the view', async () => {
    FakeEventSource.reset()
    vi.stubGlobal('EventSource', FakeEventSource)
    const incident = makeIncident({ id: 'a', summary: 'Oak on Main St.', centroid: { lat: 37.66, lon: -121.87 } })
    const me = vi
      .spyOn(authApi, 'me')
      .mockResolvedValueOnce({ displayName: 'Sam', expiresAt: '2026-12-23T06:00:00Z' })
      .mockRejectedValue(UNAUTHENTICATED)
    vi.spyOn(incidentsApi, 'listIncidents').mockResolvedValue(listPage([incident]))
    vi.spyOn(incidentsApi, 'mapIncidents').mockResolvedValue({ items: [toMapPoint(incident)], truncated: false })
    const router = await renderApp('/dispatch?type=flooding')
    expect(await screen.findByText('Oak on Main St.')).toBeInTheDocument()

    // The stream's reconnect gets a 401, which EventSource reports as a closed connection.
    act(() => FakeEventSource.latest().emitError(FakeEventSource.CLOSED))

    expect(await screen.findByRole('heading', { name: 'Dispatcher sign-in' })).toBeInTheDocument()
    expect(me.mock.calls.length).toBeGreaterThanOrEqual(2)
    const params = new URLSearchParams(router.state.location.search)
    expect(params.get('next')).toBe('/dispatch?type=flooding')
    expect(params.get('reason')).toBe('expired')
  })

  it('serves /dispatch/incident inside RequireSession', async () => {
    vi.spyOn(authApi, 'me').mockResolvedValue({ displayName: 'Sam', expiresAt: '2026-12-23T06:00:00Z' })
    vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(makeDetail({ id: 'x' }))
    await renderApp('/dispatch/incident?id=x')

    expect(await screen.findByRole('heading', { level: 1, name: 'Fallen tree' })).toBeInTheDocument()
    expect(incidentsApi.getIncident).toHaveBeenCalledWith('x', expect.anything())
  })

  it('sends /dispatch/incident without a session to login, and back afterwards', async () => {
    vi.spyOn(authApi, 'me').mockRejectedValue(UNAUTHENTICATED)
    const router = await renderApp('/dispatch/incident?id=x')

    expect(await screen.findByRole('heading', { name: 'Dispatcher sign-in' })).toBeInTheDocument()
    expect(new URLSearchParams(router.state.location.search).get('next')).toBe('/dispatch/incident?id=x')
  })

  it('serves /dispatch/work-order inside RequireSession', async () => {
    vi.spyOn(authApi, 'me').mockResolvedValue({ displayName: 'Sam', expiresAt: '2026-12-23T06:00:00Z' })
    vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(makeView({ id: 'w9' }))
    await renderApp('/dispatch/work-order?id=w9')

    expect(
      await screen.findByRole('heading', { level: 1, name: 'Fallen tree — Main St near the school (3 reports)' }),
    ).toBeInTheDocument()
    expect(workOrderApi.getWorkOrder).toHaveBeenCalledWith('w9', expect.anything())
  })

  it('sends /dispatch/work-order without a session to login', async () => {
    vi.spyOn(authApi, 'me').mockRejectedValue(UNAUTHENTICATED)
    const router = await renderApp('/dispatch/work-order?id=w9')

    expect(await screen.findByRole('heading', { name: 'Dispatcher sign-in' })).toBeInTheDocument()
    expect(new URLSearchParams(router.state.location.search).get('next')).toBe('/dispatch/work-order?id=w9')
  })

  it('/report does not load MapLibre', async () => {
    await renderApp('/report')
    expect(await screen.findByRole('heading', { name: 'Report storm damage' })).toBeInTheDocument()
  })
})

describe('createDispatchQueryClient', () => {
  it('re-checks the session when a data query gets a 401', async () => {
    const client = createDispatchQueryClient()
    const me = vi.spyOn(authApi, 'me').mockRejectedValue(UNAUTHENTICATED)
    vi.spyOn(incidentsApi, 'listIncidents').mockRejectedValue(UNAUTHENTICATED)
    client.setQueryData(sessionKey, { displayName: 'Sam', expiresAt: '2026-12-23T06:00:00Z' })
    // An active observer, as RequireSession would have; staleTime keeps it from refetching on its own.
    const unsubscribe = new QueryObserver(client, {
      queryKey: sessionKey,
      queryFn: () => authApi.me(),
      staleTime: Infinity,
    }).subscribe(() => {})
    expect(me).not.toHaveBeenCalled()

    await client
      .fetchQuery({ queryKey: ['incidents', 'list'], queryFn: () => incidentsApi.listIncidents({ filter: {}, offset: 0, limit: 50 }) })
      .catch(() => {})

    await waitFor(() => expect(me).toHaveBeenCalled())
    unsubscribe()
  })

  it('does not retry 4xx answers', () => {
    const client = createDispatchQueryClient()
    const retry = client.getDefaultOptions().queries?.retry as (count: number, error: unknown) => boolean
    expect(retry(0, new ApiError('nope', 422))).toBe(false)
    expect(retry(0, new ApiError('down', 0))).toBe(true)
    expect(retry(2, new ApiError('down', 503))).toBe(false)
  })
})
