import { act, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as incidentsApi from '../../api/incidents'
import { REFRESH_DEBOUNCE_MS } from '../../hooks/useIncidentStream'
import { sessionKey } from '../../hooks/useSession'
import { ApiError } from '../../lib/api'
import { Route, renderWithDispatchProviders, stubConfigFetch, testQueryClient } from '../../test/dispatchHarness'
import { FakeEventSource } from '../../test/fakeEventSource'
import { EVENT_CREATE, makeDetail, makeEvent } from '../../test/incidentDetailFixtures'
import IncidentPage from './IncidentPage'

const ID = makeDetail().id

function renderIncidentPage(path = `/dispatch/incident?id=${ID}`) {
  const client = testQueryClient()
  client.setQueryData(sessionKey, { displayName: 'Sam', expiresAt: '2026-12-23T06:00:00Z' })
  return renderWithDispatchProviders(
    <>
      <Route path="/dispatch/incident" element={<IncidentPage />} />
      <Route path="/dispatch" element={<p>Map page</p>} />
    </>,
    { path, client },
  )
}

beforeEach(() => {
  stubConfigFetch()
  FakeEventSource.reset()
  vi.stubGlobal('EventSource', FakeEventSource)
})

describe('IncidentPage', () => {
  it('shows the default page: header, back link, title, reasons, reports, history and footer', async () => {
    vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(makeDetail())
    renderIncidentPage()

    expect(await screen.findByRole('heading', { level: 1, name: 'Fallen tree' })).toBeInTheDocument()
    expect(screen.getByText('Sam')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Back to map' })).toHaveAttribute('href', '/dispatch')
    expect(screen.getByRole('heading', { level: 2, name: 'Why it ranks here' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 2, name: 'Reports (3)' })).toBeInTheDocument()
    expect(screen.getAllByRole('article')).toHaveLength(3)
    expect(screen.getByRole('list', { name: 'History' })).toBeInTheDocument()
    const right = screen.getByRole('region', { name: 'Work order and history' })
    expect(right).toHaveAttribute('tabindex', '0')
    expect(await screen.findByText('Demo dispatcher screen · made-up reports · not operated by Pleasanton')).toBeInTheDocument()
    expect(screen.getByRole('main')).toHaveAttribute('aria-busy', 'false')
    expect(incidentsApi.getIncident).toHaveBeenCalledWith(ID, expect.anything())
  })

  it('shows skeletons with aria-busy while loading', async () => {
    vi.spyOn(incidentsApi, 'getIncident').mockReturnValue(new Promise(() => {}))
    renderIncidentPage()

    expect(screen.getByRole('main')).toHaveAttribute('aria-busy', 'true')
    expect(screen.queryByRole('heading', { level: 1 })).not.toBeInTheDocument()
  })

  it('shows not found for a 404', async () => {
    vi.spyOn(incidentsApi, 'getIncident').mockRejectedValue(
      new ApiError("There's no incident with that ID.", 404, { code: 'INCIDENT_NOT_FOUND' }),
    )
    renderIncidentPage()

    expect(await screen.findByRole('heading', { level: 1, name: 'This incident doesn’t exist' })).toBeInTheDocument()
    expect(screen.getByText('It may have been removed, or the link is wrong.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Back to map' })).toHaveAttribute('href', '/dispatch')
  })

  it('shows the error with Retry, which loads the incident', async () => {
    const get = vi
      .spyOn(incidentsApi, 'getIncident')
      .mockRejectedValueOnce(new ApiError('The server had a problem.', 500))
      .mockResolvedValue(makeDetail())
    renderIncidentPage()

    expect(await screen.findByText('The server had a problem.')).toBeInTheDocument()
    act(() => screen.getByRole('button', { name: 'Retry' }).click())

    expect(await screen.findByRole('heading', { level: 1, name: 'Fallen tree' })).toBeInTheDocument()
    expect(get).toHaveBeenCalledTimes(2)
  })

  it('keeps data on screen, dimmed, when a refresh fails', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const get = vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(makeDetail())
    renderIncidentPage()
    await screen.findByRole('heading', { level: 1, name: 'Fallen tree' })

    get.mockRejectedValue(new ApiError('The server had a problem.', 500))
    act(() => FakeEventSource.latest().emit('incident.updated', { incident_id: ID }))
    await act(() => vi.advanceTimersByTimeAsync(REFRESH_DEBOUNCE_MS))

    expect(await screen.findByText('The server had a problem.')).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1, name: 'Fallen tree' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1 }).closest('.content')).toHaveClass('stale')
    vi.useRealTimers()
  })

  it('shows a closed incident with 0 reports', async () => {
    vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(
      makeDetail({
        status: 'closed',
        closedReason: 'duplicate',
        reports: [],
        history: [
          makeEvent({
            id: 'e-close',
            kind: 'status_change',
            actor: 'dispatcher',
            actorName: 'Sam',
            evidence: { from: 'open', to: 'closed', reason: 'duplicate', note: null },
          }),
          EVENT_CREATE,
        ],
      }),
    )
    renderIncidentPage()

    expect(await screen.findByText('No active reports — all were split or moved.')).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: 'Reopen' })).toHaveLength(2)
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
  })

  it('shows the 911 notice when a report is flagged', async () => {
    vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(makeDetail({ peopleInDanger: true }))
    renderIncidentPage()

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('A report says people may be in danger.')
    expect(within(alert).getByRole('link', { name: 'Call 911' })).toHaveAttribute('href', 'tel:911')
  })

  it('opens and cancels the close dialog from the title row', async () => {
    vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(makeDetail())
    renderIncidentPage()
    const close = await screen.findByRole('button', { name: 'Close incident' })

    act(() => close.click())
    expect(screen.getByRole('dialog', { name: 'Close this incident?' })).toBeInTheDocument()
    act(() => within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancel' }).click())
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })
})
