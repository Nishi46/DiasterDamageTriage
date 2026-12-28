import { QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { RouterProvider, createMemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as workOrderApi from '../../api/workOrder'
import { REFRESH_DEBOUNCE_MS } from '../../hooks/useIncidentStream'
import { sessionKey } from '../../hooks/useSession'
import { ApiError } from '../../lib/api'
import { AppConfigProvider } from '../../lib/config/AppConfigProvider'
import { stubConfigFetch, testQueryClient } from '../../test/dispatchHarness'
import { FakeEventSource } from '../../test/fakeEventSource'
import { installMatchMedia } from '../../test/matchMedia'
import { makeView, staleView } from '../../test/workOrderFixtures'
import WorkOrderPage from './WorkOrderPage'

const VIEW = makeView()
const ID = VIEW.workOrder.id

function renderPage() {
  const client = testQueryClient()
  client.setQueryData(sessionKey, { displayName: 'Sam', expiresAt: '2026-12-23T06:00:00Z' })
  const router = createMemoryRouter(
    [
      { path: '/dispatch/work-order', element: <WorkOrderPage /> },
      { path: '/dispatch/incident', element: <p>Incident page</p> },
      { path: '/dispatch', element: <p>Map page</p> },
    ],
    { initialEntries: [`/dispatch/work-order?id=${ID}`] },
  )
  render(
    <QueryClientProvider client={client}>
      <AppConfigProvider>
        <RouterProvider router={router} />
      </AppConfigProvider>
    </QueryClientProvider>,
  )
  return { router, client }
}

const heading = () => screen.findByRole('heading', { level: 1, name: VIEW.workOrder.title })
const approveButton = () => screen.getByRole('button', { name: 'Approve' })

beforeEach(() => {
  stubConfigFetch()
  installMatchMedia(false)
  FakeEventSource.reset()
  vi.stubGlobal('EventSource', FakeEventSource)
})

afterEach(() => {
  vi.useRealTimers()
})

describe('WorkOrderPage', () => {
  it('shows a draft: banners slot, eyebrow, title, facts before the form, then the bar', async () => {
    vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(VIEW)
    renderPage()

    const h1 = await heading()
    expect(screen.getByText('Work order · Draft')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Back to incident' })).toHaveAttribute(
      'href',
      '/dispatch/incident?id=inc-6f1',
    )
    const facts = screen.getByRole('region', { name: 'Facts from the incident' })
    const title = screen.getByRole('textbox', { name: 'Title' })
    expect(h1.compareDocumentPosition(facts) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(facts.compareDocumentPosition(title) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(title.compareDocumentPosition(approveButton()) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(approveButton()).not.toHaveAttribute('aria-disabled')
    expect(screen.getByRole('main')).toHaveAttribute('aria-busy', 'false')
    expect(workOrderApi.getWorkOrder).toHaveBeenCalledWith(ID, expect.anything())
  })

  it('has exactly one primary button: Approve', async () => {
    vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(VIEW)
    renderPage()
    await heading()
    const primaries = screen.getAllByRole('button').filter((button) => /primary/.test(button.className))
    expect(primaries.map((button) => button.textContent)).toEqual(['Approve'])
  })

  it('shows skeletons with aria-busy while loading', () => {
    vi.spyOn(workOrderApi, 'getWorkOrder').mockReturnValue(new Promise(() => {}))
    renderPage()
    expect(screen.getByRole('main')).toHaveAttribute('aria-busy', 'true')
    expect(screen.queryByRole('heading', { level: 1 })).not.toBeInTheDocument()
  })

  it('shows not found for a 404', async () => {
    vi.spyOn(workOrderApi, 'getWorkOrder').mockRejectedValue(
      new ApiError('No such work order.', 404, { code: 'WORK_ORDER_NOT_FOUND' }),
    )
    renderPage()
    expect(await screen.findByRole('heading', { level: 1, name: 'This work order doesn’t exist.' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Back to map' })).toHaveAttribute('href', '/dispatch')
  })

  it('shows the error with Retry, which loads the order', async () => {
    const get = vi
      .spyOn(workOrderApi, 'getWorkOrder')
      .mockRejectedValueOnce(new ApiError('The server had a problem.', 500))
      .mockResolvedValue(VIEW)
    renderPage()
    expect(await screen.findByText('The server had a problem.')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
    await heading()
    expect(get).toHaveBeenCalledTimes(2)
  })

  it('shows the 911 notice when a report flags people in danger', async () => {
    vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(makeView({}, { peopleInDanger: true }))
    renderPage()
    await heading()
    expect(screen.getByRole('alert')).toHaveTextContent('Call 911')
    expect(approveButton()).not.toHaveAttribute('aria-disabled')
  })

  it('unsaved changes block Approve; Save sends only the changed field and clears the markers', async () => {
    const user = userEvent.setup()
    vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(VIEW)
    const update = vi
      .spyOn(workOrderApi, 'updateWorkOrder')
      .mockResolvedValue(makeView({ version: 3, locationNote: 'East lane', editedFields: ['location_note'] }))
    renderPage()
    await heading()

    const note = screen.getByRole('textbox', { name: 'Location note' })
    await user.clear(note)
    await user.type(note, 'East lane')
    expect(screen.getByText('Not saved yet')).toBeInTheDocument()
    expect(approveButton()).toHaveAttribute('aria-disabled', 'true')
    expect(approveButton()).toHaveAccessibleDescription('Save your changes before approving.')

    await user.click(screen.getByRole('button', { name: 'Save changes' }))

    expect(update).toHaveBeenCalledWith({ id: ID, version: 2, locationNote: 'East lane' })
    await waitFor(() => expect(screen.queryByText('Not saved yet')).not.toBeInTheDocument())
    expect(screen.getByText('Edited')).toBeInTheDocument()
    expect(await screen.findByText('Changes saved')).toBeInTheDocument()
    expect(approveButton()).not.toHaveAttribute('aria-disabled')
  })

  it('a stale draft: the banner, Approve blocked, and Refresh toasts and focuses the h1', async () => {
    const user = userEvent.setup()
    vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(staleView())
    vi.spyOn(workOrderApi, 'refreshWorkOrder').mockResolvedValue({
      ...makeView({ version: 3, incidentVersion: 6, incidentReportCount: 4 }, { version: 6, reportCount: 4 }),
      changes: { updated: ['title', 'priority'], kept: ['equipment'] },
    })
    renderPage()
    await heading()

    expect(screen.getByText(/This draft is out of date\. Since .*: 3 reports → 4 reports\./)).toBeInTheDocument()
    expect(approveButton()).toHaveAccessibleDescription('Refresh the draft before approving.')

    await user.click(screen.getByRole('button', { name: 'Refresh draft' }))

    expect(workOrderApi.refreshWorkOrder).toHaveBeenCalledWith({ id: ID, version: 2 })
    expect(
      await screen.findByText('Draft refreshed — updated: title, priority. Kept your edits to: equipment.'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Refresh draft' })).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1 })).toHaveFocus()
  })

  it('Refresh is blocked while there are unsaved changes', async () => {
    const user = userEvent.setup()
    vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(staleView())
    const refresh = vi.spyOn(workOrderApi, 'refreshWorkOrder')
    renderPage()
    await heading()

    await user.type(screen.getByRole('textbox', { name: 'Description' }), ' More.')
    const button = screen.getByRole('button', { name: 'Refresh draft' })
    expect(button).toHaveAttribute('aria-disabled', 'true')
    expect(button).toHaveAccessibleDescription('Save your changes before refreshing.')
    await user.click(button)
    expect(refresh).not.toHaveBeenCalled()
  })

  it('the stream makes the draft stale without a reload', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const get = vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(VIEW)
    renderPage()
    await heading()

    get.mockResolvedValue(staleView())
    act(() => FakeEventSource.latest().emit('incident.updated', { incident_id: 'inc-6f1' }))
    await act(() => vi.advanceTimersByTimeAsync(REFRESH_DEBOUNCE_MS))

    expect(await screen.findByRole('button', { name: 'Refresh draft' })).toBeInTheDocument()
  })

  it('a version conflict shows the banner, keeps the typed text, and Reload replaces it', async () => {
    const user = userEvent.setup()
    const get = vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(VIEW)
    vi.spyOn(workOrderApi, 'updateWorkOrder').mockRejectedValue(
      new ApiError('Someone else changed it.', 409, { code: 'VERSION_CONFLICT' }),
    )
    renderPage()
    await heading()

    const title = screen.getByRole('textbox', { name: 'Title' })
    await user.clear(title)
    await user.type(title, 'My title')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))

    expect(
      await screen.findByText(
        'Someone else changed this work order. Reloading replaces what you typed with their version.',
      ),
    ).toBeInTheDocument()
    expect(title).toHaveValue('My title')
    await waitFor(() => expect(screen.getByRole('button', { name: 'Reload' })).toHaveFocus())

    get.mockResolvedValue(makeView({ version: 4, title: 'Their title' }))
    await user.click(screen.getByRole('button', { name: 'Reload' }))

    await waitFor(() => expect(screen.getByRole('textbox', { name: 'Title' })).toHaveValue('Their title'))
    expect(screen.queryByRole('button', { name: 'Reload' })).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1 })).toHaveFocus()
  })

  it('a failed Reload keeps the typed text and the banner, and shows the error', async () => {
    const user = userEvent.setup()
    const get = vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(VIEW)
    vi.spyOn(workOrderApi, 'updateWorkOrder').mockRejectedValue(
      new ApiError('Someone else changed it.', 409, { code: 'VERSION_CONFLICT' }),
    )
    renderPage()
    await heading()

    const title = screen.getByRole('textbox', { name: 'Title' })
    await user.clear(title)
    await user.type(title, 'My title')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Reload' })).toHaveFocus())

    get.mockRejectedValue(new ApiError('The server had a problem.', 500))
    await user.click(screen.getByRole('button', { name: 'Reload' }))

    expect(await screen.findByText('The server had a problem.')).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'Title' })).toHaveValue('My title')
    expect(screen.getByRole('button', { name: 'Reload' })).toBeInTheDocument()
    expect(screen.getByText('Not saved yet')).toBeInTheDocument()
  })

  it('a stale approve whose refetch fails shows the message in the dialog', async () => {
    const user = userEvent.setup()
    const get = vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(VIEW)
    vi.spyOn(workOrderApi, 'approveWorkOrder').mockRejectedValue(
      new ApiError('The incident changed since this draft was written.', 409, {
        code: 'WORK_ORDER_STALE',
        details: [{ field: 'stale_reason', message: 'INCIDENT_CHANGED' }],
      }),
    )
    renderPage()
    await heading()

    await user.click(approveButton())
    get.mockRejectedValue(new ApiError('The server had a problem.', 500))
    const dialog = screen.getByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Approve' }))

    expect(await within(dialog).findByText('The incident changed since this draft was written.')).toBeInTheDocument()
  })

  it('a refresh on a closed incident whose refetch fails shows the message', async () => {
    const user = userEvent.setup()
    const get = vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(staleView())
    vi.spyOn(workOrderApi, 'refreshWorkOrder').mockRejectedValue(
      new ApiError('This incident is no longer open.', 409, { code: 'INCIDENT_NOT_OPEN' }),
    )
    renderPage()
    await heading()

    get.mockRejectedValue(new ApiError('The server had a problem.', 500))
    await user.click(screen.getByRole('button', { name: 'Refresh draft' }))

    expect(await screen.findByText('This incident is no longer open.')).toBeInTheDocument()
  })

  it('approves through the dialog and shows the decided view', async () => {
    const user = userEvent.setup()
    vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(VIEW)
    vi.spyOn(workOrderApi, 'approveWorkOrder').mockResolvedValue(
      makeView({ status: 'approved', version: 3, decidedBy: 'Sam', decidedAt: '2026-12-22T14:20:00Z' }),
    )
    renderPage()
    await heading()

    await user.click(approveButton())
    const dialog = screen.getByRole('dialog', { name: 'Approve this work order?' })
    await user.click(within(dialog).getByRole('button', { name: 'Approve' }))

    expect(workOrderApi.approveWorkOrder).toHaveBeenCalledWith({ id: ID, version: 2 })
    expect(await screen.findByText('Work order approved')).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByText('Work order · Approved')).toBeInTheDocument()
    expect(screen.getByText(/^Approved by Sam at/)).toBeInTheDocument()
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
  })

  it('a stale approve turns into the stale line in the dialog, and the banner behind it', async () => {
    const user = userEvent.setup()
    const get = vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(VIEW)
    vi.spyOn(workOrderApi, 'approveWorkOrder').mockRejectedValue(
      new ApiError('The incident changed.', 409, {
        code: 'WORK_ORDER_STALE',
        details: [{ field: 'stale_reason', message: 'INCIDENT_CHANGED' }],
      }),
    )
    renderPage()
    await heading()

    await user.click(approveButton())
    get.mockResolvedValue(staleView())
    const dialog = screen.getByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Approve' }))

    expect(
      await within(dialog).findByText('The incident changed while this was open. Close this and refresh the draft.'),
    ).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Approve' })).toHaveAttribute('aria-disabled', 'true')
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(screen.getByRole('button', { name: 'Refresh draft' })).toBeInTheDocument()
  })

  it('an order someone already decided: the decided view and a toast naming them', async () => {
    const user = userEvent.setup()
    const get = vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(VIEW)
    vi.spyOn(workOrderApi, 'approveWorkOrder').mockRejectedValue(
      new ApiError('Already decided.', 409, { code: 'WORK_ORDER_NOT_DRAFT' }),
    )
    renderPage()
    await heading()

    get.mockResolvedValue(makeView({ status: 'rejected', decidedBy: 'Sam', rejectionReason: 'Dup', decidedAt: '2026-12-22T14:18:00Z' }))
    await user.click(approveButton())
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Approve' }))

    expect(await screen.findByText('This order was already decided by Sam.')).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByText('Work order · Rejected')).toBeInTheDocument()
  })

  it('rejects with a reason', async () => {
    const user = userEvent.setup()
    vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(VIEW)
    vi.spyOn(workOrderApi, 'rejectWorkOrder').mockResolvedValue(
      makeView({ status: 'rejected', version: 3, decidedBy: 'Sam', decidedAt: '2026-12-22T14:18:00Z', rejectionReason: 'Duplicate' }),
    )
    renderPage()
    await heading()

    await user.click(screen.getByRole('button', { name: 'Reject…' }))
    await user.type(screen.getByRole('textbox', { name: 'Reason (required)' }), 'Duplicate')
    await user.click(screen.getByRole('button', { name: 'Reject work order' }))

    expect(workOrderApi.rejectWorkOrder).toHaveBeenCalledWith({ id: ID, version: 2, reason: 'Duplicate' })
    expect(await screen.findByText('Work order rejected')).toBeInTheDocument()
    expect(screen.getByText(/^Rejected by Sam at .*: “Duplicate”$/)).toBeInTheDocument()
  })

  it('a merged draft can be rejected from the banner, and has no Refresh', async () => {
    const user = userEvent.setup()
    vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(
      makeView({ isStale: true, staleReason: 'INCIDENT_MERGED', mergedIntoId: '77d-x' }, { status: 'merged' }),
    )
    renderPage()
    await heading()

    expect(approveButton()).toHaveAccessibleDescription("This draft can't be approved. Reject it.")
    expect(screen.queryByRole('button', { name: 'Refresh draft' })).not.toBeInTheDocument()
    // The banner's Reject… comes first in the DOM; the decision bar's is the second.
    const rejects = screen.getAllByRole('button', { name: 'Reject…' })
    expect(rejects).toHaveLength(2)
    await user.click(rejects[0])
    expect(screen.getByRole('dialog', { name: 'Reject this work order?' })).toBeInTheDocument()
  })

  it('leaving with unsaved changes asks first', async () => {
    const user = userEvent.setup()
    vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(VIEW)
    const { router } = renderPage()
    await heading()

    await user.type(screen.getByRole('textbox', { name: 'Title' }), '!')
    await user.click(screen.getByRole('link', { name: 'Back to incident' }))

    const dialog = await screen.findByRole('dialog', { name: 'Leave without saving?' })
    await user.click(within(dialog).getByRole('button', { name: 'Stay' }))
    expect(router.state.location.pathname).toBe('/dispatch/work-order')

    await user.click(screen.getByRole('link', { name: 'Back to incident' }))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Leave' }))
    expect(await screen.findByText('Incident page')).toBeInTheDocument()
  })

  it('leaves without asking when nothing changed', async () => {
    const user = userEvent.setup()
    vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(VIEW)
    renderPage()
    await heading()
    await user.click(screen.getByRole('link', { name: 'Back to incident' }))
    expect(await screen.findByText('Incident page')).toBeInTheDocument()
  })

  it('at 375 px the decision bar turns static while a text input has focus', async () => {
    installMatchMedia(true)
    const user = userEvent.setup()
    vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(VIEW)
    renderPage()
    await heading()

    const bar = approveButton().closest('[class*="bar"]')
    expect(bar).not.toHaveClass('static')
    await user.click(screen.getByRole('textbox', { name: 'Title' }))
    expect(bar).toHaveClass('static')
    await user.click(screen.getByText('Work order · Draft'))
    expect(bar).not.toHaveClass('static')
    expect(screen.getByText(/^From the incident \(82 High · Fallen tree · 3 reports\)$/).tagName).toBe('SUMMARY')
  })

  it('at 375 px a press on Save right after typing lands: the bar stays put until the press ends', async () => {
    // Leaving the text field turns the bar fixed again, which moves it. Moving it between the press and the release
    // sent the release somewhere else, so tapping Save with the keyboard up did nothing on a phone.
    installMatchMedia(true)
    const user = userEvent.setup()
    vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(VIEW)
    renderPage()
    await heading()

    const bar = approveButton().closest('[class*="bar"]')
    await user.click(screen.getByRole('textbox', { name: 'Location note' }))
    expect(bar).toHaveClass('static')

    const save = screen.getByRole('button', { name: 'Save changes' })
    fireEvent.pointerDown(save)
    act(() => save.focus())
    expect(bar).toHaveClass('static')

    fireEvent.pointerUp(save)
    await waitFor(() => expect(bar).not.toHaveClass('static'))
  })

  it('at 375 px leaving a text field with the keyboard turns the bar fixed at once', async () => {
    installMatchMedia(true)
    const user = userEvent.setup()
    vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(VIEW)
    renderPage()
    await heading()

    const bar = approveButton().closest('[class*="bar"]')
    await user.click(screen.getByRole('textbox', { name: 'Location note' }))
    expect(bar).toHaveClass('static')
    act(() => screen.getByRole('button', { name: 'Save changes' }).focus())
    expect(bar).not.toHaveClass('static')
  })

  it('works when the incident is gone (incident: null): closed banner, reject only', async () => {
    vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue({
      ...makeView({ isStale: true, staleReason: 'INCIDENT_CLOSED' }),
      incident: null,
    })
    renderPage()
    await heading()
    expect(screen.getByText('The incident is closed. Reject this draft, or reopen the incident to keep it.')).toBeInTheDocument()
    expect(screen.getByTestId('live-line')).toHaveTextContent('The incident no longer exists.')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(approveButton()).toHaveAccessibleDescription("This draft can't be approved. Reject it.")
  })

  it('shows a decided order read-only, with no bar', async () => {
    vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(
      makeView({ status: 'approved', decidedBy: 'Alex', decidedAt: '2026-12-22T14:20:00Z' }),
    )
    renderPage()
    await heading()
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()
    expect(screen.getByText(/^Approved by Alex at/)).toBeInTheDocument()
  })
})
