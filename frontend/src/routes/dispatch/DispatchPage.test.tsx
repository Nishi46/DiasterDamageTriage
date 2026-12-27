import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as authApi from '../../api/auth'
import * as incidentsApi from '../../api/incidents'
import { STREAM_MAX_FAILURES } from '../../api/stream'
import { toPinFeatures } from '../../components/map/geo'
import { MapViewFactoryProvider } from '../../components/map/MapViewFactoryContext'
import { REFRESH_DEBOUNCE_MS } from '../../hooks/useIncidentStream'
import { sessionKey } from '../../hooks/useSession'
import { formatClockTime } from '../../lib/incidentLabels'
import { FakeEventSource } from '../../test/fakeEventSource'
import { createFakeMapView, fakeFactory, type FakeMapView } from '../../test/fakeMapView'
import { listPage, makeIncident, makeRanked, toMapPoint } from '../../test/incidentFixtures'
import { makeDetail } from '../../test/incidentDetailFixtures'
import { Route, renderWithDispatchProviders, stubConfigFetch, testQueryClient } from '../../test/dispatchHarness'
import type { IncidentListItem } from '../../types/incident'
import DispatchPage from './DispatchPage'

const A = makeIncident({ id: 'a', summary: 'Oak on Main St.', centroid: { lat: 37.66, lon: -121.87 } })
const B = makeIncident({ id: 'b', summary: 'Water on Hopyard Rd.', centroid: { lat: 37.69, lon: -121.82 } })

function serve(items: IncidentListItem[]) {
  vi.spyOn(incidentsApi, 'listIncidents').mockResolvedValue(listPage(items))
  vi.spyOn(incidentsApi, 'mapIncidents').mockResolvedValue({
    items: items.filter((i) => i.centroid).map(toMapPoint),
    truncated: false,
  })
}

async function renderPage(
  view: FakeMapView = createFakeMapView({ bounds: [-121.9, 37.64, -121.85, 37.68], zoom: 15 }),
  { path = '/dispatch', before = [] }: { path?: string; before?: string[] } = {},
) {
  const client = testQueryClient()
  client.setQueryData(sessionKey, { displayName: 'Sam', expiresAt: '2026-12-23T06:00:00Z' })
  const result = renderWithDispatchProviders(
    <>
      <Route
        path="/dispatch"
        element={
          <MapViewFactoryProvider factory={fakeFactory(view)}>
            <DispatchPage />
          </MapViewFactoryProvider>
        }
      />
      <Route path="/dispatch/login" element={<p>Login page</p>} />
      <Route path="/dispatch/work-order" element={<p>Work order page</p>} />
    </>,
    { path, client, before },
  )
  await screen.findByRole('listbox', { name: 'Incidents' })
  await waitFor(() => expect(view.setIncidents).toHaveBeenCalledWith(expect.arrayContaining([expect.anything()])))
  return { ...result, view }
}

function option(text: string): HTMLElement {
  const element = within(screen.getByRole('listbox')).getByText(text).closest('[role="option"]')
  if (!(element instanceof HTMLElement)) throw new Error(`no option for ${text}`)
  return element
}

async function focusListAndSelect(user: ReturnType<typeof userEvent.setup>, downs: number) {
  screen.getByRole('listbox').focus()
  for (let i = 0; i < downs; i += 1) await user.keyboard('{ArrowDown}')
  await user.keyboard(' ')
}

beforeEach(() => {
  stubConfigFetch()
  sessionStorage.clear()
})

describe('DispatchPage', () => {
  it('shows the header, the default filters line, rows and pins', async () => {
    serve([A, B])
    const { view } = await renderPage()

    expect(await screen.findByText('Damage Triage · Pleasanton')).toBeInTheDocument()
    expect(screen.getByText('Sam')).toBeInTheDocument()
    expect(screen.getByText('Filters: All types · Open · All priorities')).toBeInTheDocument()
    expect(screen.getAllByRole('option')).toHaveLength(2)
    expect(view.setIncidents).toHaveBeenLastCalledWith([toMapPoint(A), toMapPoint(B)])
    expect(incidentsApi.listIncidents).toHaveBeenCalledWith(
      { filter: { statuses: ['open'] }, offset: 0, limit: 50 },
      expect.anything(),
    )
  })

  it('shows every incident as "Not ranked yet" with the dotted pin until Feature 6 ranks them', async () => {
    serve([A, B])
    const { view } = await renderPage()

    for (const row of screen.getAllByRole('option')) {
      expect(row).toHaveAccessibleName(/^Not ranked yet, /)
      expect(row.querySelector('[data-line="3"]')).toHaveTextContent(/^Not ranked yet · /)
    }
    const points = vi.mocked(view.setIncidents).mock.lastCall?.[0] ?? []
    expect(toPinFeatures(points).features.map((f) => f.properties.icon)).toEqual(['pin-none', 'pin-none'])
  })

  it('selecting a row with Space highlights its pin, pans when out of view and opens the card', async () => {
    serve([A, B])
    const user = userEvent.setup()
    const { view } = await renderPage()

    await focusListAndSelect(user, 1)

    expect(option('Water on Hopyard Rd.')).toHaveAttribute('aria-selected', 'true')
    expect(view.select).toHaveBeenLastCalledWith('b')
    expect(view.easeTo).toHaveBeenCalledWith([B.centroid?.lon, B.centroid?.lat])
    expect(screen.getByRole('region', { name: 'Incident preview' })).toHaveTextContent('Water on Hopyard Rd.')
    expect(screen.getByRole('listbox')).toHaveFocus()
  })

  it('a pin click selects the row without moving focus', async () => {
    serve([A, B])
    const { view } = await renderPage()
    const before = screen.getByRole('button', { name: 'Sign out' })
    before.focus()

    act(() => view.emit('pinClick', 'a'))

    expect(option('Oak on Main St.')).toHaveAttribute('aria-selected', 'true')
    expect(before).toHaveFocus()
    expect(view.easeTo).not.toHaveBeenCalled()
  })

  it('Esc closes the card and returns focus to the list for a list selection', async () => {
    serve([A, B])
    const user = userEvent.setup()
    await renderPage()

    await focusListAndSelect(user, 0)
    screen.getByRole('button', { name: 'Close preview' }).focus()
    await user.keyboard('{Escape}')

    expect(screen.queryByRole('region', { name: 'Incident preview' })).not.toBeInTheDocument()
    expect(screen.getByRole('listbox')).toHaveFocus()
    expect(option('Oak on Main St.')).toHaveAttribute('aria-selected', 'false')
  })

  it('Esc returns focus to the map region for a pin selection', async () => {
    serve([A, B])
    const user = userEvent.setup()
    const { view } = await renderPage()

    act(() => view.emit('pinClick', 'a'))
    screen.getByRole('button', { name: 'Close preview' }).focus()
    await user.keyboard('{Escape}')

    expect(screen.getByRole('region', { name: 'Incident map' })).toHaveFocus()
  })

  it('an incident removed by a refresh clears the selection and shows the fallback card', async () => {
    serve([A, B])
    const user = userEvent.setup()
    const { client, view } = await renderPage()
    await focusListAndSelect(user, 1)

    serve([A])
    await act(async () => {
      await client.invalidateQueries({ queryKey: ['incidents'] })
    })

    await waitFor(() =>
      expect(screen.getByRole('region', { name: 'Incident preview' })).toHaveTextContent(
        'This incident is no longer in this view.',
      ),
    )
    expect(view.select).toHaveBeenLastCalledWith(null)
    // Focus is still in the list, so its rows are held until it leaves.
    expect(screen.getAllByRole('option')).toHaveLength(2)
    act(() => screen.getByRole('listbox').blur())
    expect(screen.getAllByRole('option')).toHaveLength(1)
  })

  it('shows the ranked reasons on the card once Feature 6 fills them', async () => {
    serve([makeRanked({ id: 'r', summary: 'Ranked one.' })])
    const user = userEvent.setup()
    await renderPage()

    await focusListAndSelect(user, 0)

    const card = screen.getByRole('region', { name: 'Incident preview' })
    expect(within(card).getByText('Road is blocked')).toBeInTheDocument()
    expect(within(card).getByRole('row', { name: 'Priority 82' })).toBeInTheDocument()
  })

  // The incident page arrives with Feature 7; until then Enter must not leave for a route that doesn't exist.
  it('Enter selects the row and opens the preview card without leaving /dispatch', async () => {
    serve([A, B])
    const user = userEvent.setup()
    const { view } = await renderPage()

    screen.getByRole('listbox').focus()
    await user.keyboard('{ArrowDown}{Enter}')

    expect(option('Water on Hopyard Rd.')).toHaveAttribute('aria-selected', 'true')
    const card = screen.getByRole('region', { name: 'Incident preview' })
    expect(card).toHaveTextContent('Water on Hopyard Rd.')
    expect(view.select).toHaveBeenLastCalledWith('b')
    expect(screen.getByTestId('location')).toHaveTextContent(/^\/dispatch$/)
  })

  it('signs out: calls logout, clears the cache and goes to login', async () => {
    serve([A])
    const user = userEvent.setup()
    const logout = vi.spyOn(authApi, 'logout').mockResolvedValue()
    const { client } = await renderPage()

    await user.click(screen.getByRole('button', { name: 'Sign out' }))

    expect(await screen.findByText('Login page')).toBeInTheDocument()
    expect(logout).toHaveBeenCalled()
    expect(client.getQueryData(sessionKey)).toBeUndefined()
  })
})

describe('DispatchPage without a stream (jsdom has no EventSource)', () => {
  it('shows Offline with the time of the last data and a Reconnect button', async () => {
    serve([A])
    await renderPage()

    expect(await screen.findByText(/^Offline · data from \d\d:\d\d$/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Reconnect' })).toBeInTheDocument()
    expect(screen.getByTestId('queue-badge')).toHaveTextContent('…')
  })
})

describe('DispatchPage with the live stream', () => {
  const STATS = { pending: 3, processing: 1, done: 120, failed: 2, extraction_paused: false, reason: null, resumes_at: null }

  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    FakeEventSource.reset()
    vi.stubGlobal('EventSource', FakeEventSource)
    vi.spyOn(authApi, 'me').mockResolvedValue({ displayName: 'Sam', expiresAt: '2026-12-23T06:00:00Z' })
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  async function renderLive() {
    const result = await renderPage()
    act(() => FakeEventSource.latest().emitOpen())
    return result
  }

  function emit(name: string, data: unknown) {
    act(() => FakeEventSource.latest().emit(name, data))
  }

  it('shows Live, the queue badge and no banner', async () => {
    serve([A])
    await renderLive()

    emit('queue.stats', STATS)

    expect(screen.getByText('Live')).toBeInTheDocument()
    expect(screen.getByTestId('queue-badge')).toHaveTextContent('3 waiting · 2 failed')
    expect(screen.queryByText(/Extraction is paused/)).not.toBeInTheDocument()
  })

  it('shows the paused banner for the daily budget only', async () => {
    serve([A])
    await renderLive()

    emit('queue.stats', { ...STATS, extraction_paused: true, reason: 'rate_limit', resumes_at: '2026-12-24T17:00:00Z' })
    expect(screen.queryByText(/Extraction is paused/)).not.toBeInTheDocument()

    emit('queue.stats', { ...STATS, extraction_paused: true, reason: 'daily_budget', resumes_at: '2026-12-24T17:00:00Z' })
    expect(screen.getByText(/Extraction is paused: daily model limit reached/)).toHaveTextContent(
      `(about ${formatClockTime('2026-12-24T17:00:00Z')}).`,
    )
  })

  it('offline hides the old queue counts and paused banner until fresh stats arrive', async () => {
    serve([A])
    await renderLive()
    emit('queue.stats', { ...STATS, extraction_paused: true, reason: 'daily_budget', resumes_at: null })
    expect(screen.getByTestId('queue-badge')).toHaveTextContent('3 waiting · 2 failed')
    expect(screen.getByText(/Extraction is paused/)).toBeInTheDocument()

    for (let i = 0; i < STREAM_MAX_FAILURES; i += 1) act(() => FakeEventSource.latest().emitError())

    expect(screen.getByTestId('queue-badge')).not.toHaveTextContent('waiting')
    expect(screen.getByTestId('queue-badge')).toHaveAccessibleName('Queue: counts unavailable while offline')
    expect(screen.queryByText(/Extraction is paused/)).not.toBeInTheDocument()

    await userEvent.setup({ advanceTimers: vi.advanceTimersByTime }).click(screen.getByRole('button', { name: 'Reconnect' }))
    act(() => FakeEventSource.latest().emitOpen())
    expect(screen.getByTestId('queue-badge')).not.toHaveTextContent('waiting')

    emit('queue.stats', { ...STATS, pending: 1, failed: 0 })
    expect(screen.getByTestId('queue-badge')).toHaveTextContent('1 waiting')
  })

  it('an incident.updated refreshes list and map once, after the debounce', async () => {
    serve([A])
    await renderLive()
    const listCalls = vi.mocked(incidentsApi.listIncidents).mock.calls.length
    const mapCalls = vi.mocked(incidentsApi.mapIncidents).mock.calls.length

    emit('incident.updated', { incident_id: 'a' })
    emit('incident.updated', { incident_id: 'b' })
    await act(() => vi.advanceTimersByTimeAsync(REFRESH_DEBOUNCE_MS))

    expect(vi.mocked(incidentsApi.listIncidents).mock.calls.length).toBe(listCalls + 1)
    expect(vi.mocked(incidentsApi.mapIncidents).mock.calls.length).toBe(mapCalls + 1)
  })

  it('while the list is held its rows stay still, but the map updates; the pill applies the rest', async () => {
    serve([A, B])
    const { view } = await renderLive()
    act(() => screen.getByRole('listbox').focus())

    const C = makeRanked({ id: 'c', summary: 'Line down on Stanley Blvd.', centroid: { lat: 37.67, lon: -121.86 } })
    serve([C, A, B])
    emit('incident.updated', { incident_id: 'c' })
    await act(() => vi.advanceTimersByTimeAsync(REFRESH_DEBOUNCE_MS))

    await waitFor(() => expect(view.setIncidents).toHaveBeenLastCalledWith([toMapPoint(C), toMapPoint(A), toMapPoint(B)]))
    expect(screen.getAllByRole('option')).toHaveLength(2)
    const pill = screen.getByRole('button', { name: '1 update · 1 new High — show' })

    await act(async () => pill.click())

    expect(screen.getAllByRole('option')).toHaveLength(3)
    expect(option('Line down on Stanley Blvd.')).toHaveTextContent('Updated: new')
  })
})

describe('DispatchPage ?incident= (the work order page\'s "Open in map")', () => {
  it('selects a linked incident that is in view, without panning, and opens its card', async () => {
    serve([A, B])
    const { view } = await renderPage(undefined, { path: '/dispatch?incident=a' })

    await waitFor(() => expect(view.select).toHaveBeenLastCalledWith('a'))
    expect(option('Oak on Main St.')).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('region', { name: 'Incident preview' })).toHaveTextContent('Oak on Main St.')
    expect(view.easeTo).not.toHaveBeenCalled()
  })

  it('pans to a linked incident outside the viewport', async () => {
    serve([A, B])
    const { view } = await renderPage(undefined, { path: '/dispatch?incident=b' })

    await waitFor(() => expect(view.easeTo).toHaveBeenCalledWith([B.centroid?.lon, B.centroid?.lat]))
    expect(view.select).toHaveBeenLastCalledWith('b')
  })

  it('clears the parameter with replace, so Back skips it and a refresh does not re-select', async () => {
    serve([A, B])
    const user = userEvent.setup()
    await renderPage(undefined, { path: '/dispatch?incident=a', before: ['/dispatch/work-order?id=w1'] })

    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent(/^\/dispatch$/))
    expect(screen.getByRole('region', { name: 'Incident preview' })).toBeInTheDocument()
    await user.click(screen.getByTestId('back'))
    expect(await screen.findByText('Work order page')).toBeInTheDocument()
  })

  it('opens the fallback card for a linked incident that is not in the list or on the map', async () => {
    serve([A, B])
    vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(
      makeDetail({ id: 'z', status: 'closed', closedReason: 'resolved' }),
    )
    const { view } = await renderPage(undefined, { path: '/dispatch?incident=z' })

    const card = await screen.findByRole('region', { name: 'Incident preview' })
    await waitFor(() => expect(card).toHaveTextContent('Closed'))
    expect(within(card).getByRole('link', { name: 'Open incident' })).toHaveAttribute(
      'href',
      '/dispatch/incident?id=z',
    )
    expect(incidentsApi.getIncident).toHaveBeenCalledWith('z', expect.anything())
    expect(view.select).not.toHaveBeenCalledWith('z')
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent(/^\/dispatch$/))
  })

  it('does nothing without the parameter', async () => {
    serve([A, B])
    await renderPage()
    expect(screen.queryByRole('region', { name: 'Incident preview' })).not.toBeInTheDocument()
  })
})
