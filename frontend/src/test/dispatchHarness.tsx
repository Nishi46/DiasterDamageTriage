/* eslint-disable react-refresh/only-export-components -- test helpers, never hot-reloaded */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from 'react-router'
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

// The browser's Back button, for tests that check a navigation replaced its history entry.
export function BackProbe() {
  const navigate = useNavigate()
  return (
    <button type="button" data-testid="back" onClick={() => void navigate(-1)}>
      History back
    </button>
  )
}

// `before`: history entries ahead of `path`, so going back has somewhere to land.
export function renderWithDispatchProviders(
  routes: ReactNode,
  { path, client = testQueryClient(), before = [] }: { path: string; client?: QueryClient; before?: string[] },
) {
  const result = render(
    <QueryClientProvider client={client}>
      <AppConfigProvider>
        <MemoryRouter initialEntries={[...before, path]} initialIndex={before.length}>
          <Routes>{routes}</Routes>
          <LocationProbe />
          {before.length > 0 && <BackProbe />}
        </MemoryRouter>
      </AppConfigProvider>
    </QueryClientProvider>,
  )
  return { ...result, client }
}

export { Route }
