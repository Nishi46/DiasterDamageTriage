import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { DecisionBar, type DecisionBarProps } from './DecisionBar'

function renderBar(props: Partial<DecisionBarProps> = {}) {
  const handlers = { onSave: vi.fn(), onApprove: vi.fn(), onReject: vi.fn() }
  const result = render(
    <DecisionBar
      approveReason={null}
      saveReason={null}
      saving={false}
      approving={false}
      staticPosition={false}
      {...handlers}
      {...props}
    />,
  )
  return { ...result, ...handlers }
}

describe('DecisionBar', () => {
  it('puts Save, Approve and Reject… in that DOM order, Approve primary', () => {
    renderBar()
    const names = screen.getAllByRole('button').map((button) => button.textContent)
    expect(names).toEqual(['Save changes', 'Approve', 'Reject…'])
    expect(screen.getByRole('button', { name: 'Approve' }).className).toMatch(/primary/)
    expect(screen.getByRole('button', { name: 'Save changes' }).className).toMatch(/secondary/)
  })

  it('runs each action when enabled', async () => {
    const user = userEvent.setup()
    const { onSave, onApprove, onReject } = renderBar()
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    await user.click(screen.getByRole('button', { name: 'Approve' }))
    await user.click(screen.getByRole('button', { name: 'Reject…' }))
    expect(onSave).toHaveBeenCalled()
    expect(onApprove).toHaveBeenCalled()
    expect(onReject).toHaveBeenCalled()
  })

  it.each([
    'Refresh the draft before approving.',
    "This draft can't be approved. Reject it.",
    'Fix the highlighted field before approving.',
    'Save your changes before approving.',
  ])('shows the reason "%s", linked to an aria-disabled Approve', (reason) => {
    renderBar({ approveReason: reason })
    const approve = screen.getByRole('button', { name: 'Approve' })
    expect(approve).toHaveAttribute('aria-disabled', 'true')
    expect(approve).toHaveAccessibleDescription(reason)
    expect(screen.getAllByText(reason)).toHaveLength(1)
  })

  it('activating a blocked Approve moves focus to the reason and does nothing else', async () => {
    const user = userEvent.setup()
    const { onApprove } = renderBar({ approveReason: 'Save your changes before approving.' })
    await user.click(screen.getByRole('button', { name: 'Approve' }))
    expect(onApprove).not.toHaveBeenCalled()
    expect(screen.getByText('Save your changes before approving.')).toHaveFocus()
  })

  it('shows no reason line when Approve is enabled', () => {
    renderBar()
    expect(screen.getByRole('status')).toBeEmptyDOMElement()
  })

  it('approving shows a spinner and blocks a second click', async () => {
    const user = userEvent.setup()
    const { onApprove } = renderBar({ approving: true })
    const approve = screen.getByRole('button', { name: 'Approving…' })
    expect(approve).toHaveAttribute('aria-disabled', 'true')
    await user.click(approve)
    expect(onApprove).not.toHaveBeenCalled()
  })

  it('Save is aria-disabled with its reason, and shows Saving… while saving', async () => {
    const user = userEvent.setup()
    const { onSave, rerender } = renderBar({ saveReason: 'There are no changes to save.' })
    const save = screen.getByRole('button', { name: 'Save changes' })
    expect(save).toHaveAttribute('aria-disabled', 'true')
    expect(save).toHaveAccessibleDescription('There are no changes to save.')
    await user.click(save)
    expect(onSave).not.toHaveBeenCalled()

    rerender(
      <DecisionBar
        approveReason={null}
        saveReason={null}
        saving
        approving={false}
        staticPosition={false}
        onSave={onSave}
        onApprove={vi.fn()}
        onReject={vi.fn()}
      />,
    )
    expect(screen.getByRole('button', { name: 'Saving…' })).toHaveAttribute('aria-disabled', 'true')
  })

  it('takes the static class while a text input has focus', () => {
    const { container, rerender } = renderBar()
    expect(container.firstChild).not.toHaveClass('static')
    rerender(
      <DecisionBar
        approveReason={null}
        saveReason={null}
        saving={false}
        approving={false}
        staticPosition
        onSave={vi.fn()}
        onApprove={vi.fn()}
        onReject={vi.fn()}
      />,
    )
    expect(container.firstChild).toHaveClass('static')
  })
})
