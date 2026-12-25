import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { formatClockTime } from '../../lib/incidentLabels'
import { T_REPORT_3, makeDetail } from '../../test/incidentDetailFixtures'
import { IncidentTitle } from './IncidentTitle'

describe('IncidentTitle', () => {
  it('shows the badge, the type as h1 and line 2 for an open incident', async () => {
    const user = userEvent.setup()
    const onCloseIncident = vi.fn()
    render(<IncidentTitle detail={makeDetail()} onCloseIncident={onCloseIncident} onReopen={vi.fn()} />)

    expect(screen.getByRole('heading', { level: 1, name: 'Fallen tree' })).toBeInTheDocument()
    expect(screen.getByText('82')).toBeInTheDocument()
    expect(screen.getByText(`Open · 3 reports · ±35 m · GPS · updated ${formatClockTime(T_REPORT_3)}`)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Close incident' }))
    expect(onCloseIncident).toHaveBeenCalled()
  })

  it('reads "Unclassified" without a type, and 1 report', () => {
    render(
      <IncidentTitle
        detail={makeDetail({ damageType: null, reports: [makeDetail().reports[0]] })}
        onCloseIncident={vi.fn()}
        onReopen={vi.fn()}
      />,
    )
    expect(screen.getByRole('heading', { level: 1, name: 'Unclassified' })).toBeInTheDocument()
    expect(screen.getByText(/^Open · 1 report · /)).toBeInTheDocument()
  })

  it('switches to Reopen and the closed status word on a closed incident', async () => {
    const user = userEvent.setup()
    const onReopen = vi.fn()
    render(
      <IncidentTitle
        detail={makeDetail({ status: 'closed', closedReason: 'not_actionable' })}
        onCloseIncident={vi.fn()}
        onReopen={onReopen}
      />,
    )

    expect(screen.getByText(/^Closed — not actionable · 3 reports/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Close incident' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Reopen' }))
    expect(onReopen).toHaveBeenCalled()
  })
})
