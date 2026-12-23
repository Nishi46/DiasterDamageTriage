import { act, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { Bbox } from '../../lib/geo'
import { makeIncident, toMapPoint } from '../../test/incidentFixtures'
import { createFakeMapView, fakeFactory } from '../../test/fakeMapView'
import { IncidentMap, type IncidentMapProps } from './IncidentMap'
import { MapViewFactoryProvider } from './MapViewFactoryContext'

const TOWN: Bbox = [-121.95, 37.61, -121.8, 37.71]
const A = toMapPoint(makeIncident({ id: 'a', centroid: { lat: 37.66, lon: -121.87 } }))
const B = toMapPoint(makeIncident({ id: 'b', centroid: { lat: 37.65, lon: -121.86 } }))

function setup(overrides: Partial<IncidentMapProps> = {}, view = createFakeMapView()) {
  const factory = fakeFactory(view)
  const props: IncidentMapProps = {
    bbox: TOWN,
    status: 'ready',
    points: [A],
    truncated: false,
    listTotal: 1,
    selectedId: null,
    selectionOrigin: null,
    onSelect: vi.fn(),
    ...overrides,
  }
  const result = render(
    <MapViewFactoryProvider factory={factory}>
      <IncidentMap {...props} />
    </MapViewFactoryProvider>,
  )
  const rerender = (next: Partial<IncidentMapProps>) =>
    result.rerender(
      <MapViewFactoryProvider factory={factory}>
        <IncidentMap {...props} {...next} />
      </MapViewFactoryProvider>,
    )
  return { view, factory, props, rerender }
}

describe('IncidentMap', () => {
  it('is a focusable region named "Incident map", created once with the town bbox', async () => {
    const { factory, view } = setup()

    const region = screen.getByRole('region', { name: 'Incident map' })
    expect(region).toHaveAttribute('tabindex', '0')
    await waitFor(() => expect(view.setIncidents).toHaveBeenCalledWith([A]))
    expect(factory).toHaveBeenCalledTimes(1)
    expect(factory.mock.calls[0][1]).toEqual({ bbox: TOWN })
  })

  it('updates data in place instead of re-creating the view', async () => {
    const { factory, view, rerender } = setup()
    await waitFor(() => expect(view.setIncidents).toHaveBeenCalledTimes(1))

    rerender({ points: [A, B] })

    await waitFor(() => expect(view.setIncidents).toHaveBeenLastCalledWith([A, B]))
    expect(view.setIncidents).toHaveBeenCalledTimes(2)
    expect(factory).toHaveBeenCalledTimes(1)
  })

  it('recomputes circles on moveEnd, and draws them only from zoom 14', async () => {
    const view = createFakeMapView({ bounds: TOWN, zoom: 12 })
    setup({}, view)
    await waitFor(() => expect(view.setCircles).toHaveBeenCalled())
    expect(vi.mocked(view.setCircles).mock.lastCall?.[0].features).toHaveLength(0)

    view.viewport = { bounds: TOWN, zoom: 15 }
    act(() => view.emit('moveEnd'))

    expect(vi.mocked(view.setCircles).mock.lastCall?.[0].features).toHaveLength(1)
  })

  it('selects on pin click', async () => {
    const { view, props } = setup()
    await waitFor(() => expect(view.on).toHaveBeenCalled())

    act(() => view.emit('pinClick', 'a'))

    expect(props.onSelect).toHaveBeenCalledWith('a')
  })

  it('passes the selection to the view and pans only for an out-of-view selection from the list', async () => {
    const view = createFakeMapView({ bounds: [-121.9, 37.64, -121.865, 37.7], zoom: 15 })
    const { rerender } = setup({ points: [A, B] }, view)
    await waitFor(() => expect(view.setIncidents).toHaveBeenCalled())

    rerender({ points: [A, B], selectedId: 'a', selectionOrigin: 'list' })
    await waitFor(() => expect(view.select).toHaveBeenLastCalledWith('a'))
    expect(view.easeTo).not.toHaveBeenCalled()

    rerender({ points: [A, B], selectedId: 'b', selectionOrigin: 'list' })
    await waitFor(() => expect(view.easeTo).toHaveBeenCalledWith([B.lon, B.lat]))

    rerender({ points: [A, B], selectedId: null, selectionOrigin: null })
    await waitFor(() => expect(view.select).toHaveBeenLastCalledWith(null))
  })

  it('shows the loading overlay on first load', () => {
    setup({ status: 'loading', points: [] })
    expect(screen.getByText('Loading incidents…')).toBeInTheDocument()
  })

  it('stacks the truncated notice above the tiles notice', async () => {
    const points = Array.from({ length: 2000 }, (_, i) => ({ ...A, id: `p${i}` }))
    const { view } = setup({ points, truncated: true, listTotal: 2314 })
    await waitFor(() => expect(view.on).toHaveBeenCalled())

    act(() => view.emit('tilesFailed'))

    const truncated = screen.getByText('Showing the top 2,000 incidents by priority. The list has all 2,314.')
    const tiles = screen.getByText('Map tiles unavailable. Locations are still shown.')
    expect(truncated.compareDocumentPosition(tiles) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('destroys the view on unmount', async () => {
    const view = createFakeMapView()
    const factory = fakeFactory(view)
    const { unmount } = render(
      <MapViewFactoryProvider factory={factory}>
        <IncidentMap
          bbox={TOWN}
          status="ready"
          points={[]}
          truncated={false}
          listTotal={0}
          selectedId={null}
          selectionOrigin={null}
          onSelect={() => {}}
        />
      </MapViewFactoryProvider>,
    )
    await waitFor(() => expect(view.setIncidents).toHaveBeenCalled())
    unmount()
    expect(view.destroy).toHaveBeenCalled()
  })
})
