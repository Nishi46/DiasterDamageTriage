import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as incidentsApi from '../../api/incidents'
import { sessionKey } from '../../hooks/useSession'
import IncidentPage from '../../routes/dispatch/IncidentPage'
import { Route, renderWithDispatchProviders, stubConfigFetch, testQueryClient } from '../../test/dispatchHarness'
import { FakeEventSource } from '../../test/fakeEventSource'
import { makeDetail } from '../../test/incidentDetailFixtures'
import { T_DRAFTED } from '../../test/workOrderFixtures'
import type { IncidentDetail } from '../../types/incident'
import { WorkOrderSlotMount } from './WorkOrderSlotMount'

function renderIncidentPage(detail: IncidentDetail) {
  vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(detail)
  const client = testQueryClient()
  client.setQueryData(sessionKey, { displayName: 'Sam', expiresAt: '2026-12-23T06:00:00Z' })
  return renderWithDispatchProviders(<Route path="/dispatch/incident" element={<IncidentPage />} />, {
    path: `/dispatch/incident?id=${detail.id}`,
    client,
  })
}

const primaries = () =>
  [...document.querySelectorAll<HTMLElement>('button, a[href]')].filter((element) =>
    /(^|\s)\S*primary\S*/i.test(element.className),
  )

beforeEach(() => {
  stubConfigFetch()
  FakeEventSource.reset()
  vi.stubGlobal('EventSource', FakeEventSource)
})

describe('WorkOrderSlotMount', () => {
  it('renders the slot from the detail’s workOrder', async () => {
    renderIncidentPage(
      makeDetail({
        workOrder: {
          id: 'w1',
          status: 'draft',
          isStale: false,
          staleReason: null,
          draftedAt: T_DRAFTED,
          decidedBy: null,
          decidedAt: null,
          rejectionReason: null,
          descriptionSource: 'template',
          canDraft: false,
        },
      }),
    )
    expect(await screen.findByRole('heading', { level: 2, name: 'Work order' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open draft' })).toHaveAttribute('href', '/dispatch/work-order?id=w1')
  })

  it('keeps exactly one primary on the incident page, demoting the slot while reports are selected', async () => {
    const user = userEvent.setup()
    renderIncidentPage(makeDetail({ workOrder: null }))
    const draft = await screen.findByRole('button', { name: 'Draft work order' })

    expect(primaries()).toEqual([draft])

    await user.click(screen.getByRole('checkbox', { name: /^Select report 2:/ }))
    const split = screen.getByRole('button', { name: 'Split into new incident' })
    expect(primaries()).toEqual([split])
    expect(screen.getByRole('button', { name: 'Draft work order' }).className).toMatch(/secondary/)
  })

  it('passes primaryDemoted through', () => {
    renderWithDispatchProviders(
      <Route path="/x" element={<WorkOrderSlotMount incident={makeDetail({ workOrder: null })} primaryDemoted />} />,
      { path: '/x' },
    )
    expect(screen.getByRole('button', { name: 'Draft work order' }).className).toMatch(/secondary/)
  })
})
