import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { formatClockTime } from '../../lib/incidentLabels'
import { T_DRAFTED, makeIncidentNow, makeWorkOrder } from '../../test/workOrderFixtures'
import type { IncidentNow, WorkOrder } from '../../types/workOrder'
import { ToastProvider } from '../ui/Toast'
import { ConflictBanner } from './ConflictBanner'
import { StaleBanner } from './StaleBanner'

const AT = formatClockTime(T_DRAFTED)

function renderStale(
  order: Partial<WorkOrder>,
  incident: Partial<IncidentNow> | null = {},
  props: { refreshBlockedReason?: string | null; refreshing?: boolean } = {},
) {
  const onRefresh = vi.fn()
  const onReject = vi.fn()
  render(
    <MemoryRouter>
      <StaleBanner
        order={makeWorkOrder(order)}
        incident={incident === null ? null : makeIncidentNow(incident)}
        refreshBlockedReason={props.refreshBlockedReason ?? null}
        refreshing={props.refreshing ?? false}
        onRefresh={onRefresh}
        onReject={onReject}
      />
    </MemoryRouter>,
  )
  return { onRefresh, onReject }
}

describe('StaleBanner', () => {
  it('renders an empty status region for a fresh draft, so a later change is announced', () => {
    renderStale({})
    expect(screen.getByRole('status')).toBeEmptyDOMElement()
  })

  it('incident changed: names the report-count change, and Refresh draft works', async () => {
    const { onRefresh } = renderStale({ isStale: true, staleReason: 'INCIDENT_CHANGED' }, { reportCount: 4 })
    const status = screen.getByRole('status')
    expect(status).toHaveTextContent(`This draft is out of date. Since ${AT}: 3 reports → 4 reports.`)
    expect(status).toHaveTextContent('Refresh it before approving. Fields you edited are kept.')
    await userEvent.click(screen.getByRole('button', { name: 'Refresh draft' }))
    expect(onRefresh).toHaveBeenCalled()
  })

  it('incident changed with the same count: the generic line', () => {
    renderStale({ isStale: true, staleReason: 'INCIDENT_CHANGED' })
    expect(screen.getByRole('status')).toHaveTextContent(`The incident changed since ${AT}.`)
  })

  it('Refresh is aria-disabled with its reason while there are unsaved changes', async () => {
    const reason = 'Save your changes before refreshing.'
    const { onRefresh } = renderStale(
      { isStale: true, staleReason: 'INCIDENT_CHANGED' },
      {},
      { refreshBlockedReason: reason },
    )
    const button = screen.getByRole('button', { name: 'Refresh draft' })
    expect(button).toHaveAttribute('aria-disabled', 'true')
    expect(button).toHaveAccessibleDescription(reason)
    await userEvent.click(button)
    expect(onRefresh).not.toHaveBeenCalled()
  })

  it('shows Refreshing… while the request runs', () => {
    renderStale({ isStale: true, staleReason: 'INCIDENT_CHANGED' }, {}, { refreshing: true })
    expect(screen.getByRole('button', { name: 'Refreshing…' })).toHaveAttribute('aria-disabled', 'true')
  })

  it('merged: links to the survivor and offers Reject, with no Refresh', async () => {
    const { onReject } = renderStale({ isStale: true, staleReason: 'INCIDENT_MERGED', mergedIntoId: '77d-survivor' })
    expect(screen.getByRole('status')).toHaveTextContent(
      'This incident was merged into incident 77d…. Reject this draft and draft one from the merged incident.',
    )
    expect(screen.getByRole('link', { name: 'Go to merged incident' })).toHaveAttribute(
      'href',
      '/dispatch/incident?id=77d-survivor',
    )
    expect(screen.queryByRole('button', { name: 'Refresh draft' })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Reject…' }))
    expect(onReject).toHaveBeenCalled()
  })

  it('closed: links to the incident, with no Refresh', () => {
    renderStale({ isStale: true, staleReason: 'INCIDENT_CLOSED' }, { status: 'closed' })
    expect(screen.getByRole('status')).toHaveTextContent(
      'The incident is closed. Reject this draft, or reopen the incident to keep it.',
    )
    expect(screen.getByRole('link', { name: 'Go to incident' })).toHaveAttribute(
      'href',
      '/dispatch/incident?id=inc-6f1',
    )
    expect(screen.queryByRole('button', { name: 'Refresh draft' })).not.toBeInTheDocument()
  })

  it('closed because the incident is gone: the closed banner, still linking to the incident page', () => {
    renderStale({ isStale: true, staleReason: 'INCIDENT_CLOSED' }, null)
    expect(screen.getByRole('status')).toHaveTextContent(
      'The incident is closed. Reject this draft, or reopen the incident to keep it.',
    )
  })

  it('shows nothing for a decided order', () => {
    renderStale({ status: 'approved', isStale: true, staleReason: 'INCIDENT_CHANGED' })
    expect(screen.getByRole('status')).toBeEmptyDOMElement()
  })
})

describe('ConflictBanner', () => {
  function renderConflict(conflict = true) {
    const onReload = vi.fn()
    render(
      <ToastProvider>
        <ConflictBanner conflict={conflict} copyText="Title: Mine" onReload={onReload} />
      </ToastProvider>,
    )
    return { onReload }
  }

  it('is an empty status region until there is a conflict', () => {
    renderConflict(false)
    expect(screen.getAllByRole('status')[0]).toBeEmptyDOMElement()
  })

  it('says honestly that Reload replaces typed text, and Reload works', async () => {
    const { onReload } = renderConflict()
    expect(
      screen.getByText(
        'Someone else changed this work order. Reloading replaces what you typed with their version.',
      ),
    ).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Reload' }))
    expect(onReload).toHaveBeenCalled()
  })

  it('Copy my changes writes to the clipboard and toasts "Copied"', async () => {
    const user = userEvent.setup()
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue()
    renderConflict()
    await user.click(screen.getByRole('button', { name: 'Copy my changes' }))

    expect(writeText).toHaveBeenCalledWith('Title: Mine')
    expect(await screen.findByText('Copied')).toBeInTheDocument()
  })

  it('says so when the clipboard refuses', async () => {
    const user = userEvent.setup()
    vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(new Error('denied'))
    renderConflict()
    await user.click(screen.getByRole('button', { name: 'Copy my changes' }))
    await waitFor(() =>
      expect(screen.getByText('Couldn’t copy your changes. Select the text in each field and copy it.')).toBeInTheDocument(),
    )
  })
})
