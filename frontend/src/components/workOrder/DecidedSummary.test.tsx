import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { formatClockTime } from '../../lib/incidentLabels'
import { CREW_OPTIONS, T_DECIDED, makeWorkOrder } from '../../test/workOrderFixtures'
import type { WorkOrder } from '../../types/workOrder'
import { DecidedSummary } from './DecidedSummary'

const AT = formatClockTime(T_DECIDED)

function renderSummary(order: Partial<WorkOrder>) {
  return render(<DecidedSummary order={makeWorkOrder(order)} crewOptions={CREW_OPTIONS} />)
}

describe('DecidedSummary', () => {
  it('approved: who and when, and that it is final', () => {
    renderSummary({ status: 'approved', decidedBy: 'Sam', decidedAt: T_DECIDED })
    expect(screen.getByText(`Approved by Sam at ${AT}`)).toBeInTheDocument()
    expect(
      screen.getByText('This order is final. To change the job, reopen or split the incident and draft again.'),
    ).toBeInTheDocument()
  })

  it('rejected: who, when and the reason', () => {
    renderSummary({ status: 'rejected', decidedBy: 'Sam', decidedAt: T_DECIDED, rejectionReason: 'Duplicate of 9c3' })
    expect(screen.getByText(`Rejected by Sam at ${AT}: “Duplicate of 9c3”`)).toBeInTheDocument()
  })

  it('shows every field as plain text, with numbered lists and no inputs', () => {
    renderSummary({ status: 'approved', decidedBy: 'Sam', decidedAt: T_DECIDED, dispatcherNotes: 'Call first' })
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
    expect(screen.getByText('A large oak is down across both lanes of Main St near the school, blocking traffic.')).toBeInTheDocument()
    expect(screen.getByText('Main St near the school')).toBeInTheDocument()
    expect(screen.getByText('Tree crew')).toBeInTheDocument()
    const equipment = screen.getByRole('list', { name: 'Equipment' })
    expect(equipment.tagName).toBe('OL')
    expect(within(equipment).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      'Chainsaw',
      'Chipper',
      'Cones',
    ])
    expect(screen.getByRole('list', { name: 'Safety notes' })).toBeInTheDocument()
    expect(screen.getByText('Call first')).toBeInTheDocument()
  })

  it('says "None" for empty optional fields and lists', () => {
    renderSummary({ status: 'approved', decidedBy: 'Sam', decidedAt: T_DECIDED, locationNote: null, equipment: [] })
    expect(screen.getAllByText('None').length).toBeGreaterThanOrEqual(2)
  })
})
