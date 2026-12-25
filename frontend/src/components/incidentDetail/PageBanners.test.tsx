import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { formatClockTime } from '../../lib/incidentLabels'
import { EVENT_CREATE, makeDetail, makeEvent } from '../../test/incidentDetailFixtures'
import { PageBanners, type PageBannersProps } from './PageBanners'

const CLOSED_AT = '2026-12-22T15:02:00Z'
const CLOSED = makeDetail({
  status: 'closed',
  closedReason: 'resolved',
  history: [
    makeEvent({
      id: 'e-close',
      kind: 'status_change',
      actor: 'dispatcher',
      actorName: 'Sam',
      createdAt: CLOSED_AT,
      evidence: { from: 'open', to: 'closed', reason: 'resolved', note: 'Crew cleared it' },
    }),
    EVENT_CREATE,
  ],
})

function renderBanners(props: Partial<PageBannersProps> = {}) {
  const handlers = { onReload: vi.fn(), onReopen: vi.fn() }
  const result = render(
    <PageBanners detail={makeDetail()} conflict={false} redirected={false} focusReloadKey={0} {...handlers} {...props} />,
  )
  return { ...result, ...handlers }
}

describe('PageBanners', () => {
  it('shows nothing for a plain open incident, but keeps the status region mounted', () => {
    renderBanners()
    expect(screen.getByRole('status')).toBeEmptyDOMElement()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('shows the conflict banner with Reload', async () => {
    const user = userEvent.setup()
    const { onReload } = renderBanners({ conflict: true })

    expect(screen.getByRole('status')).toHaveTextContent(
      'This incident changed while you were looking. Reload to see the latest — your selection stays until you do.',
    )
    await user.click(screen.getByRole('button', { name: 'Reload' }))
    expect(onReload).toHaveBeenCalled()
  })

  it('moves focus to Reload when asked', () => {
    const { rerender, onReload, onReopen } = renderBanners({ conflict: true })
    expect(screen.getByRole('button', { name: 'Reload' })).not.toHaveFocus()

    rerender(
      <PageBanners detail={makeDetail()} conflict redirected={false} focusReloadKey={1} onReload={onReload} onReopen={onReopen} />,
    )
    expect(screen.getByRole('button', { name: 'Reload' })).toHaveFocus()
  })

  it('shows the redirected banner', () => {
    renderBanners({ redirected: true })
    expect(screen.getByText('The incident you opened was merged into this one.')).toBeInTheDocument()
  })

  it('shows the closed banner with who, when, the note and Reopen', async () => {
    const user = userEvent.setup()
    const { onReopen } = renderBanners({ detail: CLOSED })

    expect(screen.getByText(`Closed — resolved · by Sam at ${formatClockTime(CLOSED_AT)}: “Crew cleared it”`)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Reopen' }))
    expect(onReopen).toHaveBeenCalled()
  })

  it('shows the 911 notice first when flagged', () => {
    renderBanners({ detail: makeDetail({ peopleInDanger: true }), conflict: true, redirected: true })

    const texts = [...document.querySelectorAll('[data-banner]')].map((el) => el.getAttribute('data-banner'))
    expect(texts).toEqual(['emergency', 'conflict', 'redirected'])
    expect(screen.getByRole('alert')).toBeInTheDocument()
  })
})
