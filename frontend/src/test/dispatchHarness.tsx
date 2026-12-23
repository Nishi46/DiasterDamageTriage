/* eslint-disable react-refresh/only-export-components -- test helpers, never hot-reloaded */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { vi } from 'vitest'
import { AppConfigProvider } from '../lib/config/AppConfigProvider'

export const CONFIG_BODY = {
  town_name: 'Pleasanton',
  town_bbox: [-121.95, 37.61, -121.8, 37.71],
  town_center: [-121.8747, 37.6624],
}

// Answers GET /api/v1/config; every other URL fails loudly so a test can't hit the network by accident.
// API modules (auth, incidents) are mocked with vi.spyOn in each test.
export function stubConfigFetch() {
  const fetchMock = vi.fn(async (url: string) => {
    if (url === '/api/v1/config') return new Response(JSON.stringify(CONFIG_BODY), { status: 200 })
    throw new Error(`unexpected fetch ${url}`)
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

export function testQueryClient() {
  return new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
}

// Shows where the router ended up, so tests can assert on redirects.
export function LocationProbe() {
  const location = useLocation()
  return <div data-testid="location">{location.pathname + location.search}</div>
}

export function renderWithDispatchProviders(
  routes: ReactNode,
  { path, client = testQueryClient() }: { path: string; client?: QueryClient },
) {
  const result = render(
    <QueryClientProvider client={client}>
      <AppConfigProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>{routes}</Routes>
          <LocationProbe />
        </MemoryRouter>
      </AppConfigProvider>
    </QueryClientProvider>,
  )
  return { ...result, client }
}

export { Route }
