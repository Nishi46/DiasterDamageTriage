import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as incidentsApi from '../../api/incidents'
import { REFRESH_DEBOUNCE_MS } from '../../hooks/useIncidentStream'
import { sessionKey } from '../../hooks/useSession'
import { ApiError } from '../../lib/api'
import { Route, renderWithDispatchProviders, stubConfigFetch, testQueryClient } from '../../test/dispatchHarness'
import { FakeEventSource } from '../../test/fakeEventSource'
import { REPORT_1, REPORT_2, makeDetail } from '../../test/incidentDetailFixtures'
import IncidentPage from './IncidentPage'

const DETAIL = makeDetail()
const ID = DETAIL.id
const SURVIVOR = '77d00000-0000-4000-8000-000000000002'
const CONFLICT = new ApiError('This incident changed. Reload it.', 409, { code: 'VERSION_CONFLICT' })

function renderPage(path = `/dispatch/incident?id=${ID}`, before: string[] = []) {
  const client = testQueryClient()
  client.setQueryData(sessionKey, { displayName: 'Sam', expiresAt: '2026-12-23T06:00:00Z' })
  return renderWithDispatchProviders(
    <>
      <Route path="/dispatch/incident" element={<IncidentPage />} />
      <Route path="/dispatch" element={<p>Map page</p>} />
    </>,
    { path, client, before },
  )
}

const checkbox = (n: number) => screen.getByRole('checkbox', { name: new RegExp(`^Select report ${n}:`) })

async function streamChange(id = ID) {
  act(() => FakeEventSource.latest().emit('incident.updated', { incident_id: id }))
  await act(() => vi.advanceTimersByTimeAsync(REFRESH_DEBOUNCE_MS))
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  stubConfigFetch()
  FakeEventSource.reset()
  vi.stubGlobal('EventSource', FakeEventSource)
})

afterEach(() => {
  vi.useRealTimers()
})

describe('IncidentPage flows', () => {
  it('redirects a merged incident: one request, the URL replaced and the banner shown', async () => {
    const get = vi
      .spyOn(incidentsApi, 'getIncident')
      .mockResolvedValue(makeDetail({ id: SURVIVOR, redirectedFrom: 'old-id' }))
    renderPage('/dispatch/incident?id=old-id')

    expect(await screen.findByText('The incident you opened was merged into this one.')).toBeInTheDocument()
    expect(screen.getByTestId('location')).toHaveTextContent(`/dispatch/incident?id=${SURVIVOR}`)
    expect(get).toHaveBeenCalledTimes(1)
    expect(get).toHaveBeenCalledWith('old-id', expect.anything())
  })

  it('splits: confirms, toasts with a link, clears the selection and refetches', async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    const get = vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(DETAIL)
    const split = vi.spyOn(incidentsApi, 'splitIncident').mockResolvedValue({
      source: { id: ID, version: 5, reportCount: 1, priority: 70 },
      created: { id: 'new-1', version: 1, reportCount: 2, priority: 60 },
      mergeBlocksCreated: 2,
    })
    renderPage()
    await screen.findByRole('heading', { level: 1 })

    await user.click(checkbox(2))
    await user.click(checkbox(3))
    expect(screen.getByRole('toolbar')).toHaveTextContent('2 of 3 reports selected')
    await user.click(within(screen.getByRole('toolbar')).getByRole('button', { name: 'Split into new incident' }))
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Split into new incident' }))

    expect(split).toHaveBeenCalledWith({ incidentId: ID, reportIds: ['r2', 'r3'], expectedVersion: 4 })
    expect(await screen.findByText('Split 2 reports into a new incident')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open new incident' })).toHaveAttribute('href', '/dispatch/incident?id=new-1')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.queryByRole('toolbar')).not.toBeInTheDocument()
    await waitFor(() => expect(get.mock.calls.length).toBeGreaterThan(1))
  })

  it('a 409 from split closes the dialog, shows the banner, focuses Reload and keeps the selection', async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(DETAIL)
    vi.spyOn(incidentsApi, 'splitIncident').mockRejectedValue(CONFLICT)
    renderPage()
    await screen.findByRole('heading', { level: 1 })

    await user.click(checkbox(2))
    await user.click(within(screen.getByRole('toolbar')).getByRole('button', { name: 'Split into new incident' }))
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Split into new incident' }))

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(screen.getByText(/This incident changed while you were looking./)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Reload' })).toHaveFocus()
    expect(checkbox(2)).toBeChecked()
  })

  it('Reload keeps reports still here selected and says how many moved', async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    const get = vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(DETAIL)
    vi.spyOn(incidentsApi, 'splitIncident').mockRejectedValue(CONFLICT)
    renderPage()
    await screen.findByRole('heading', { level: 1 })
    await user.click(checkbox(1))
    await user.click(checkbox(3))
    await user.click(within(screen.getByRole('toolbar')).getByRole('button', { name: 'Split into new incident' }))
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Split into new incident' }))
    await screen.findByRole('button', { name: 'Reload' })

    get.mockResolvedValue(makeDetail({ version: 5, reports: [REPORT_1, REPORT_2] }))
    await user.click(screen.getByRole('button', { name: 'Reload' }))

    expect(await screen.findByText('1 selected report moved to another incident and was unselected.')).toBeInTheDocument()
    expect(screen.queryByText(/This incident changed while you were looking./)).not.toBeInTheDocument()
    expect(checkbox(1)).toBeChecked()
    expect(checkbox(2)).not.toBeChecked()
    expect(screen.getByRole('toolbar')).toHaveTextContent('1 of 2 reports selected')
  })

  it('a stream change with nothing selected refetches quietly', async () => {
    const get = vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(DETAIL)
    renderPage()
    await screen.findByRole('heading', { level: 1 })
    const calls = get.mock.calls.length

    get.mockResolvedValue(makeDetail({ version: 5, priority: 90 }))
    await streamChange()

    await waitFor(() => expect(get.mock.calls.length).toBe(calls + 1))
    expect((await screen.findAllByText('90')).length).toBeGreaterThan(0)
    expect(screen.queryByText(/This incident changed while you were looking./)).not.toBeInTheDocument()
  })

  it('ignores stream changes to other incidents', async () => {
    const get = vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(DETAIL)
    renderPage()
    await screen.findByRole('heading', { level: 1 })
    const calls = get.mock.calls.length

    await streamChange('someone-else')

    expect(get.mock.calls.length).toBe(calls)
  })

  it('with a selection, a same-version change updates quietly', async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    const get = vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(DETAIL)
    renderPage()
    await screen.findByRole('heading', { level: 1 })
    await user.click(checkbox(2))

    get.mockResolvedValue(makeDetail({ priority: 90 }))
    await streamChange()

    expect((await screen.findAllByText('90')).length).toBeGreaterThan(0)
    expect(screen.queryByText(/This incident changed while you were looking./)).not.toBeInTheDocument()
    expect(checkbox(2)).toBeChecked()
  })

  it('with a selection, a new version shows the banner and keeps the old data', async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    const get = vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(DETAIL)
    renderPage()
    await screen.findByRole('heading', { level: 1 })
    await user.click(checkbox(2))

    get.mockResolvedValue(makeDetail({ version: 5, reports: [REPORT_1, REPORT_2] }))
    await streamChange()

    expect(await screen.findByText(/This incident changed while you were looking./)).toBeInTheDocument()
    expect(screen.getAllByRole('article')).toHaveLength(3)
    expect(checkbox(2)).toBeChecked()
  })

  it('closes with a reason, then shows the closed state after the refetch', async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    const get = vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(DETAIL)
    const close = vi
      .spyOn(incidentsApi, 'closeIncident')
      .mockResolvedValue({ id: ID, status: 'closed', closedReason: 'resolved', version: 5 })
    renderPage()
    await user.click(await screen.findByRole('button', { name: 'Close incident' }))

    await user.click(screen.getByRole('radio', { name: 'Resolved — the damage has been dealt with' }))
    get.mockResolvedValue(makeDetail({ status: 'closed', closedReason: 'resolved', version: 5 }))
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Close incident' }))

    expect(close).toHaveBeenCalledWith({ incidentId: ID, expectedVersion: 4, reason: 'resolved' })
    expect(await screen.findByText('Incident closed')).toBeInTheDocument()
    expect(await screen.findByText(/^Closed — resolved · 3 reports/)).toBeInTheDocument()
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
  })

  it('undoes from a card after confirming', async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(DETAIL)
    const undo = vi.spyOn(incidentsApi, 'undoMerge').mockResolvedValue({
      source: { id: ID, version: 5, reportCount: 2, priority: 70 },
      target: { id: 'new-2', version: 1, reportCount: 1, priority: 50, restored: false },
      reportIdsMoved: ['r3'],
      reportIdsSkipped: [],
      mergeBlocksCreated: 2,
    })
    renderPage()
    await screen.findByRole('heading', { level: 1 })

    const card = screen.getAllByRole('article')[2]
    await user.click(within(card).getByRole('button', { name: /Undo this merge/ }))
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Undo merge' }))

    expect(undo).toHaveBeenCalledWith({ incidentId: ID, eventId: 'e-merge-3', expectedVersion: 4 })
    expect(await screen.findByText('Moved 1 report to a new incident')).toBeInTheDocument()
  })

  it('keeps a 400 in the dialog', async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(DETAIL)
    vi.spyOn(incidentsApi, 'splitIncident').mockRejectedValue(
      new ApiError('At least one report has to stay in the incident.', 400, { code: 'SPLIT_WOULD_EMPTY_INCIDENT' }),
    )
    renderPage()
    await screen.findByRole('heading', { level: 1 })
    await user.click(checkbox(2))
    await user.click(within(screen.getByRole('toolbar')).getByRole('button', { name: 'Split into new incident' }))
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Split into new incident' }))

    expect(await within(screen.getByRole('dialog')).findByText('At least one report has to stay in the incident.')).toBeInTheDocument()
    expect(screen.queryByText(/This incident changed while you were looking./)).not.toBeInTheDocument()
  })

  it('the redirect replaces the history entry, so Back skips the merged ID', async () => {
    vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(makeDetail({ id: SURVIVOR, redirectedFrom: 'old-id' }))
    renderPage('/dispatch/incident?id=old-id', ['/dispatch'])
    await screen.findByText('The incident you opened was merged into this one.')
    expect(screen.getByTestId('location')).toHaveTextContent(`/dispatch/incident?id=${SURVIVOR}`)

    fireEvent.click(screen.getByTestId('back'))

    expect(await screen.findByText('Map page')).toBeInTheDocument()
    expect(screen.getByTestId('location')).toHaveTextContent(/^\/dispatch$/)
  })

  it('a 409 on close with nothing selected holds the old data through a stream change, banner and all', async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    const get = vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(DETAIL)
    vi.spyOn(incidentsApi, 'closeIncident').mockRejectedValue(CONFLICT)
    renderPage()
    await user.click(await screen.findByRole('button', { name: 'Close incident' }))
    await user.click(screen.getByRole('radio', { name: 'Resolved — the damage has been dealt with' }))
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Close incident' }))
    await screen.findByRole('button', { name: 'Reload' })
    const calls = get.mock.calls.length

    get.mockResolvedValue(makeDetail({ version: 5, priority: 90, reports: [REPORT_1, REPORT_2] }))
    await streamChange()

    await waitFor(() => expect(get.mock.calls.length).toBeGreaterThan(calls))
    expect(screen.getByText(/This incident changed while you were looking./)).toBeInTheDocument()
    expect(screen.getAllByRole('article')).toHaveLength(3)
    expect(screen.queryByText('90')).not.toBeInTheDocument()
  })

  // Safari and Firefox don't focus a button on click: the page names the opener itself.
  it('Cancel returns focus to the button that opened the dialog, even when the click left it unfocused', async () => {
    vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(DETAIL)
    renderPage()
    const opener = await screen.findByRole('button', { name: 'Close incident' })

    fireEvent.click(opener)
    expect(opener).not.toHaveFocus()
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancel' }))

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Close incident' })).toHaveFocus()
  })

  it('after a split the toolbar button is gone, so focus lands on the page heading', async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(DETAIL)
    vi.spyOn(incidentsApi, 'splitIncident').mockResolvedValue({
      source: { id: ID, version: 5, reportCount: 2, priority: 70 },
      created: { id: 'new-1', version: 1, reportCount: 1, priority: 60 },
      mergeBlocksCreated: 2,
    })
    renderPage()
    await screen.findByRole('heading', { level: 1 })
    await user.click(checkbox(2))
    await user.click(within(screen.getByRole('toolbar')).getByRole('button', { name: 'Split into new incident' }))
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Split into new incident' }))

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    const heading = screen.getByRole('heading', { level: 1 })
    expect(heading).toHaveFocus()
    expect(heading).toHaveAttribute('tabindex', '-1')
  })

  it('after a close, focus moves to Reopen once the closed incident loads', async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    const get = vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(DETAIL)
    vi.spyOn(incidentsApi, 'closeIncident').mockResolvedValue({
      id: ID,
      status: 'closed',
      closedReason: 'resolved',
      version: 5,
    })
    renderPage()
    await user.click(await screen.findByRole('button', { name: 'Close incident' }))
    await user.click(screen.getByRole('radio', { name: 'Resolved — the damage has been dealt with' }))
    get.mockResolvedValue(makeDetail({ status: 'closed', closedReason: 'resolved', version: 5 }))
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Close incident' }))

    await screen.findByText(/^Closed — resolved · 3 reports/)
    const title = screen.getByRole('heading', { level: 1 }).closest('div')?.parentElement as HTMLElement
    await waitFor(() => expect(within(title).getByRole('button', { name: 'Reopen' })).toHaveFocus())
  })

  it('after a reopen, focus moves to Close incident once the open incident loads', async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    const get = vi
      .spyOn(incidentsApi, 'getIncident')
      .mockResolvedValue(makeDetail({ status: 'closed', closedReason: 'resolved', version: 5 }))
    vi.spyOn(incidentsApi, 'reopenIncident').mockResolvedValue({ id: ID, status: 'open', closedReason: null, version: 6 })
    renderPage()
    await screen.findByText(/^Closed — resolved · 3 reports/)
    const title = screen.getByRole('heading', { level: 1 }).closest('div')?.parentElement as HTMLElement
    await user.click(within(title).getByRole('button', { name: 'Reopen' }))
    get.mockResolvedValue(makeDetail({ version: 6 }))
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Reopen' }))

    await waitFor(() => expect(screen.getByRole('button', { name: 'Close incident' })).toHaveFocus())
  })
})
