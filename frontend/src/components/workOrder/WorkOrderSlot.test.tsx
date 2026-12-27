import { QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import * as workOrderApi from '../../api/workOrder'
import { workOrderKey } from '../../hooks/useWorkOrder'
import { ApiError } from '../../lib/api'
import { formatClockTime } from '../../lib/incidentLabels'
import { LocationProbe, testQueryClient } from '../../test/dispatchHarness'
import { makeDetail } from '../../test/incidentDetailFixtures'
import { T_DECIDED, T_DRAFTED, makeView } from '../../test/workOrderFixtures'
import type { IncidentDetail, WorkOrderSummary } from '../../types/incident'
import { WorkOrderSlot } from './WorkOrderSlot'

const DRAFTED = formatClockTime(T_DRAFTED)
const DECIDED = formatClockTime(T_DECIDED)

function summary(overrides: Partial<WorkOrderSummary> = {}): WorkOrderSummary {
  return {
    id: 'w1',
    status: 'draft',
    isStale: false,
    staleReason: null,
    draftedAt: T_DRAFTED,
    decidedBy: null,
    decidedAt: null,
    rejectionReason: null,
    descriptionSource: 'llm',
    canDraft: false,
    ...overrides,
  }
}

function renderSlot(detail: Partial<IncidentDetail>, primaryDemoted = false) {
  const client = testQueryClient()
  const incident = makeDetail(detail)
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[`/dispatch/incident?id=${incident.id}`]}>
        <Routes>
          <Route path="/dispatch/incident" element={<WorkOrderSlot incident={incident} primaryDemoted={primaryDemoted} />} />
          <Route path="/dispatch/work-order" element={<p>Work order page</p>} />
        </Routes>
        <LocationProbe />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return { client, incident }
}

const isPrimary = (element: HTMLElement) => /primary/i.test(element.className)

describe('WorkOrderSlot', () => {
  it('open, no order: says so, with a primary Draft button', () => {
    renderSlot({ workOrder: null })
    expect(screen.getByRole('heading', { level: 2, name: 'Work order' })).toBeInTheDocument()
    expect(screen.getByText('No work order yet.')).toBeInTheDocument()
    expect(isPrimary(screen.getByRole('button', { name: 'Draft work order' }))).toBe(true)
  })

  it('drafts, caches the order and opens its page', async () => {
    const user = userEvent.setup()
    const view = makeView({ id: 'w-new' })
    vi.spyOn(workOrderApi, 'draftWorkOrder').mockResolvedValue({ ...view, created: true })
    const { client, incident } = renderSlot({ workOrder: null })

    await user.click(screen.getByRole('button', { name: 'Draft work order' }))

    expect(workOrderApi.draftWorkOrder).toHaveBeenCalledWith(incident.id)
    expect(await screen.findByText('Work order page')).toBeInTheDocument()
    expect(screen.getByTestId('location')).toHaveTextContent('/dispatch/work-order?id=w-new')
    expect(client.getQueryData(workOrderKey('w-new'))).toEqual(view)
  })

  it('"Drafting…" disables the button and is announced', async () => {
    const user = userEvent.setup()
    vi.spyOn(workOrderApi, 'draftWorkOrder').mockReturnValue(new Promise(() => {}))
    renderSlot({ workOrder: null })

    await user.click(screen.getByRole('button', { name: 'Draft work order' }))

    const button = await screen.findByRole('button', { name: 'Drafting…' })
    expect(button).toHaveAttribute('aria-disabled', 'true')
    const live = screen.getByText('Drafting… usually under 10 seconds').closest('[aria-live]')
    expect(live).toHaveAttribute('aria-live', 'polite')
    await user.click(button)
    expect(workOrderApi.draftWorkOrder).toHaveBeenCalledTimes(1)
  })

  it('a 5xx shows the message and Try again', async () => {
    const user = userEvent.setup()
    const draft = vi
      .spyOn(workOrderApi, 'draftWorkOrder')
      .mockRejectedValueOnce(new ApiError('The server had a problem.', 500))
      .mockResolvedValue({ ...makeView(), created: true })
    renderSlot({ workOrder: null })

    await user.click(screen.getByRole('button', { name: 'Draft work order' }))
    expect(await screen.findByText('The server had a problem.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(draft).toHaveBeenCalledTimes(2))
    expect(await screen.findByText('Work order page')).toBeInTheDocument()
  })

  it('a 409 refetches the incident so the slot catches up', async () => {
    const user = userEvent.setup()
    vi.spyOn(workOrderApi, 'draftWorkOrder').mockRejectedValue(
      new ApiError('This incident already has an approved work order.', 409, { code: 'WORK_ORDER_ALREADY_APPROVED' }),
    )
    const { client, incident } = renderSlot({ workOrder: null })
    const invalidate = vi.spyOn(client, 'invalidateQueries')

    await user.click(screen.getByRole('button', { name: 'Draft work order' }))

    expect(await screen.findByText('This incident already has an approved work order.')).toBeInTheDocument()
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['incident', incident.id] })
  })

  it('draft: when it started and who wrote it, with Open draft', () => {
    renderSlot({ workOrder: summary() })
    expect(screen.getByText(`Draft · started ${DRAFTED} · AI-drafted`)).toBeInTheDocument()
    const open = screen.getByRole('link', { name: 'Open draft' })
    expect(open).toHaveAttribute('href', '/dispatch/work-order?id=w1')
    expect(isPrimary(open)).toBe(true)
    expect(screen.queryByRole('button', { name: 'Draft work order' })).not.toBeInTheDocument()
  })

  it('draft from the template says so', () => {
    renderSlot({ workOrder: summary({ descriptionSource: 'template' }) })
    expect(screen.getByText(`Draft · started ${DRAFTED} · template`)).toBeInTheDocument()
  })

  it('stale draft: says it is out of date', () => {
    renderSlot({ workOrder: summary({ isStale: true, staleReason: 'INCIDENT_CHANGED' }) })
    expect(screen.getByText(`Draft out of date — the incident changed since ${DRAFTED}`)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open draft' })).toBeInTheDocument()
  })

  it('approved: who and when, View work order secondary, and no Draft while canDraft is false', () => {
    renderSlot({ workOrder: summary({ status: 'approved', decidedBy: 'Sam', decidedAt: T_DECIDED }) })
    expect(screen.getByText(`Approved by Sam at ${DECIDED}`)).toBeInTheDocument()
    const view = screen.getByRole('link', { name: 'View work order' })
    expect(isPrimary(view)).toBe(false)
    expect(screen.queryByRole('button', { name: 'Draft work order' })).not.toBeInTheDocument()
  })

  it('approved, then the incident changed (canDraft): Draft is offered again', () => {
    renderSlot({
      workOrder: summary({ status: 'approved', decidedBy: 'Sam', decidedAt: T_DECIDED, canDraft: true }),
    })
    expect(screen.getByRole('button', { name: 'Draft work order' })).toBeInTheDocument()
  })

  it('rejected: who, when and why, and Draft work order', () => {
    renderSlot({
      workOrder: summary({
        status: 'rejected',
        decidedBy: 'Sam',
        decidedAt: T_DECIDED,
        rejectionReason: 'Duplicate of 9c3',
        canDraft: true,
      }),
    })
    expect(screen.getByText(`Rejected by Sam at ${DECIDED}: “Duplicate of 9c3”`)).toBeInTheDocument()
    expect(isPrimary(screen.getByRole('button', { name: 'Draft work order' }))).toBe(true)
  })

  it('closed: asks to reopen, and links an existing order', () => {
    renderSlot({ status: 'closed', closedReason: 'resolved', workOrder: summary({ status: 'approved', decidedBy: 'Sam', decidedAt: T_DECIDED }) })
    expect(screen.getByText('Reopen the incident to draft a work order.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'View work order' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Draft work order' })).not.toBeInTheDocument()
  })

  it('closed with no order: only the reopen line', () => {
    renderSlot({ status: 'closed', closedReason: 'resolved', workOrder: null })
    expect(screen.getByText('Reopen the incident to draft a work order.')).toBeInTheDocument()
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
  })

  it('merged with no order: renders nothing', () => {
    renderSlot({ status: 'merged', workOrder: null })
    expect(screen.queryByRole('heading', { name: 'Work order' })).not.toBeInTheDocument()
  })

  it('primaryDemoted makes the main button secondary', () => {
    renderSlot({ workOrder: null }, true)
    expect(isPrimary(screen.getByRole('button', { name: 'Draft work order' }))).toBe(false)
  })

  it('primaryDemoted makes Open draft secondary', () => {
    renderSlot({ workOrder: summary() }, true)
    expect(isPrimary(screen.getByRole('link', { name: 'Open draft' }))).toBe(false)
  })
})
