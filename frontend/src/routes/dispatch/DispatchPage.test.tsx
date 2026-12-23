import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as authApi from '../../api/auth'
import * as incidentsApi from '../../api/incidents'
import { toPinFeatures } from '../../components/map/geo'
import { MapViewFactoryProvider } from '../../components/map/MapViewFactoryContext'
import { sessionKey } from '../../hooks/useSession'
import { createFakeMapView, fakeFactory, type FakeMapView } from '../../test/fakeMapView'
import { listPage, makeIncident, makeRanked, toMapPoint } from '../../test/incidentFixtures'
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

async function renderPage(view: FakeMapView = createFakeMapView({ bounds: [-121.9, 37.64, -121.85, 37.68], zoom: 15 })) {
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
    </>,
    { path: '/dispatch', client },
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

    await waitFor(() => expect(screen.getAllByRole('option')).toHaveLength(1))
    expect(screen.getByRole('region', { name: 'Incident preview' })).toHaveTextContent(
      'This incident is no longer in this view.',
    )
    expect(view.select).toHaveBeenLastCalledWith(null)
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
