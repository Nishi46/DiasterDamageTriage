import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useRef, useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { formatClockTime } from '../../lib/incidentLabels'
import { T_DRAFTED, makeWorkOrder } from '../../test/workOrderFixtures'
import type { StaleReason, WorkOrder } from '../../types/workOrder'
import { ApproveDialog } from './ApproveDialog'
import { LeaveDialog } from './LeaveDialog'
import { REASON_MAX, RejectDialog } from './RejectDialog'

function renderApprove(
  order: Partial<WorkOrder> = {},
  props: { staleReason?: StaleReason | null; sending?: boolean; error?: string | null } = {},
) {
  const onConfirm = vi.fn()
  const onCancel = vi.fn()
  const result = render(
    <ApproveDialog
      order={makeWorkOrder(order)}
      crewLabel="Tree crew"
      staleReason={props.staleReason ?? null}
      sending={props.sending ?? false}
      error={props.error ?? null}
      onConfirm={onConfirm}
      onCancel={onCancel}
      opener={null}
    />,
  )
  return { ...result, onConfirm, onCancel }
}

describe('ApproveDialog', () => {
  it('summarises what is being approved, honestly', () => {
    renderApprove()
    expect(screen.getByRole('dialog', { name: 'Approve this work order?' })).toBeInTheDocument()
    expect(screen.getByText('Fallen tree — Main St near the school (3 reports)')).toBeInTheDocument()
    expect(screen.getByText(`Based on 3 reports, as of ${formatClockTime(T_DRAFTED)}`)).toBeInTheDocument()
    expect(screen.getByText('Tree crew · 3 items of equipment · 1 safety note')).toBeInTheDocument()
    expect(
      screen.getByText(
        "Approving marks this order as approved for dispatch. This demo doesn't contact any crew. The order can't be edited afterwards.",
      ),
    ).toBeInTheDocument()
  })

  it('says when the description is AI-drafted and unedited', () => {
    renderApprove()
    expect(screen.getByText("The description is AI-drafted and you haven't edited it.")).toBeInTheDocument()
  })

  it('leaves that line out once the description was edited, or for the template', () => {
    const { unmount } = renderApprove({ editedFields: ['description'] })
    expect(screen.queryByText(/AI-drafted and you haven't/)).not.toBeInTheDocument()
    unmount()
    renderApprove({ descriptionSource: 'template' })
    expect(screen.queryByText(/AI-drafted and you haven't/)).not.toBeInTheDocument()
  })

  it('confirms and cancels', async () => {
    const user = userEvent.setup()
    const { onConfirm, onCancel } = renderApprove()
    await user.click(screen.getByRole('button', { name: 'Approve' }))
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(onConfirm).toHaveBeenCalledTimes(1)
    expect(onCancel).toHaveBeenCalledTimes(1)
  })

  it('the stale line appears when the prop flips while open, blocks Approve and takes focus', async () => {
    const user = userEvent.setup()
    const { onConfirm, rerender } = renderApprove()
    rerender(
      <ApproveDialog
        order={makeWorkOrder()}
        crewLabel="Tree crew"
        staleReason="INCIDENT_CHANGED"
        sending={false}
        error={null}
        onConfirm={onConfirm}
        onCancel={vi.fn()}
        opener={null}
      />,
    )
    const line = screen.getByText('The incident changed while this was open. Close this and refresh the draft.')
    await waitFor(() => expect(line).toHaveFocus())
    const approve = screen.getByRole('button', { name: 'Approve' })
    expect(approve).toHaveAttribute('aria-disabled', 'true')
    await user.click(approve)
    expect(onConfirm).not.toHaveBeenCalled()
  })

  it('merged or closed: the line says reject', () => {
    renderApprove({}, { staleReason: 'INCIDENT_MERGED' })
    expect(
      screen.getByText(
        "The incident was merged or closed while this was open. This draft can't be approved — close this and reject it.",
      ),
    ).toBeInTheDocument()
  })

  it('shows Approving… while sending', () => {
    renderApprove({}, { sending: true })
    expect(screen.getByRole('button', { name: 'Approving…' })).toHaveAttribute('aria-disabled', 'true')
  })

  it('shows a server error in a summary', () => {
    renderApprove({}, { error: 'The server had a problem.' })
    expect(screen.getByRole('region', { name: 'There is a problem' })).toHaveTextContent('The server had a problem.')
  })
})

function RejectHarness({
  onConfirm,
  error = null,
  staleReason = null,
}: {
  onConfirm: (reason: string) => void
  error?: string | null
  staleReason?: StaleReason | null
}) {
  const [open, setOpen] = useState(false)
  const opener = useRef<HTMLButtonElement>(null)
  return (
    <main>
      <button ref={opener} type="button" onClick={() => setOpen(true)}>
        Reject…
      </button>
      {open && (
        <RejectDialog
          sending={false}
          error={error}
          staleReason={staleReason}
          onConfirm={onConfirm}
          onCancel={() => setOpen(false)}
          opener={opener}
        />
      )}
    </main>
  )
}

describe('RejectDialog', () => {
  it('needs a reason: an empty one shows the summary linked to the field', async () => {
    const user = userEvent.setup()
    const onConfirm = vi.fn()
    render(<RejectHarness onConfirm={onConfirm} />)
    await user.click(screen.getByRole('button', { name: 'Reject…' }))
    await user.click(screen.getByRole('button', { name: 'Reject work order' }))

    expect(onConfirm).not.toHaveBeenCalled()
    const link = screen.getByRole('link', { name: 'Give a reason for rejecting' })
    const field = screen.getByRole('textbox', { name: 'Reason (required)' })
    expect(link).toHaveAttribute('href', `#${field.id}`)
    expect(field).toHaveAttribute('aria-invalid', 'true')
  })

  it('sends the trimmed reason', async () => {
    const user = userEvent.setup()
    const onConfirm = vi.fn()
    render(<RejectHarness onConfirm={onConfirm} />)
    await user.click(screen.getByRole('button', { name: 'Reject…' }))
    await user.type(screen.getByRole('textbox', { name: 'Reason (required)' }), '  Duplicate of incident 9c3  ')
    await user.click(screen.getByRole('button', { name: 'Reject work order' }))
    expect(onConfirm).toHaveBeenCalledWith('Duplicate of incident 9c3')
  })

  it('counts to 500 and refuses more', async () => {
    const user = userEvent.setup()
    const onConfirm = vi.fn()
    render(<RejectHarness onConfirm={onConfirm} />)
    await user.click(screen.getByRole('button', { name: 'Reject…' }))
    await user.click(screen.getByRole('textbox', { name: 'Reason (required)' }))
    await user.paste('x'.repeat(REASON_MAX + 1))
    expect(screen.getByText(`${REASON_MAX + 1} / ${REASON_MAX}`)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Reject work order' }))
    expect(onConfirm).not.toHaveBeenCalled()
    expect(screen.getByRole('link', { name: 'Keep the reason to 500 characters or fewer.' })).toBeInTheDocument()
  })

  it('uses the emergency colour for the confirm, not the primary teal', async () => {
    const user = userEvent.setup()
    render(<RejectHarness onConfirm={vi.fn()} />)
    await user.click(screen.getByRole('button', { name: 'Reject…' }))
    expect(screen.getByRole('button', { name: 'Reject work order' }).className).toMatch(/emergency/)
    expect(screen.getByText('The incident stays open, and you can draft a new order later.')).toBeInTheDocument()
  })

  it.each([
    ['INCIDENT_CLOSED', 'The incident stays closed. Reopen it to draft a new order.'],
    ['INCIDENT_MERGED', 'The incident was merged into another. Draft a new order from that one.'],
    ['INCIDENT_CHANGED', 'The incident stays open, and you can draft a new order later.'],
  ] as const)('says what happens next when the draft is stale (%s)', async (staleReason, line) => {
    const user = userEvent.setup()
    render(<RejectHarness onConfirm={vi.fn()} staleReason={staleReason} />)
    await user.click(screen.getByRole('button', { name: 'Reject…' }))
    expect(screen.getByText(line)).toBeInTheDocument()
    expect(screen.getAllByText(/stays open|stays closed|merged into another/)).toHaveLength(1)
  })

  it('returns focus to the opener on close', async () => {
    const user = userEvent.setup()
    render(<RejectHarness onConfirm={vi.fn()} />)
    await user.click(screen.getByRole('button', { name: 'Reject…' }))
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.getByRole('button', { name: 'Reject…' })).toHaveFocus()
  })
})

describe('LeaveDialog', () => {
  it('asks, with Stay as the primary', async () => {
    const user = userEvent.setup()
    const onStay = vi.fn()
    const onLeave = vi.fn()
    render(<LeaveDialog onStay={onStay} onLeave={onLeave} />)
    expect(screen.getByRole('dialog', { name: 'Leave without saving?' })).toHaveTextContent(
      'Your changes to this draft will be lost.',
    )
    expect(screen.getByRole('button', { name: 'Stay' }).className).toMatch(/primary/)
    await user.click(screen.getByRole('button', { name: 'Leave' }))
    expect(onLeave).toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Stay' }))
    expect(onStay).toHaveBeenCalled()
  })
})
