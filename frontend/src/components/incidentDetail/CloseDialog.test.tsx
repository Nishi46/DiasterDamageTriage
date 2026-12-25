import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { CloseDialog, NOTE_MAX, ReopenDialog } from './CloseDialog'

describe('CloseDialog', () => {
  it('offers the four reasons as radio buttons and sends the choice with the note', async () => {
    const user = userEvent.setup()
    const onConfirm = vi.fn()
    render(<CloseDialog sending={false} error={null} onConfirm={onConfirm} onCancel={vi.fn()} />)

    expect(screen.getByRole('dialog', { name: 'Close this incident?' })).toBeInTheDocument()
    expect(screen.getAllByRole('radio')).toHaveLength(4)
    await user.click(screen.getByRole('radio', { name: 'Resolved — the damage has been dealt with' }))
    await user.type(screen.getByRole('textbox', { name: 'Note (optional)' }), 'Crew cleared it')
    expect(screen.getByText('15 / 500')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Close incident' }))

    expect(onConfirm).toHaveBeenCalledWith({ reason: 'resolved', note: 'Crew cleared it' })
  })

  it('leaves out an empty note', async () => {
    const user = userEvent.setup()
    const onConfirm = vi.fn()
    render(<CloseDialog sending={false} error={null} onConfirm={onConfirm} onCancel={vi.fn()} />)

    await user.click(screen.getByRole('radio', { name: 'Invalid — not real damage' }))
    await user.click(screen.getByRole('button', { name: 'Close incident' }))

    expect(onConfirm).toHaveBeenCalledWith({ reason: 'invalid' })
  })

  it('asks for a reason in an error summary linked to the group', async () => {
    const user = userEvent.setup()
    const onConfirm = vi.fn()
    render(<CloseDialog sending={false} error={null} onConfirm={onConfirm} onCancel={vi.fn()} />)

    await user.click(screen.getByRole('button', { name: 'Close incident' }))

    expect(onConfirm).not.toHaveBeenCalled()
    const link = screen.getByRole('link', { name: 'Choose a reason' })
    expect(link.getAttribute('href')).toBe(`#${screen.getAllByRole('radio')[0].id}`)
    expect(screen.getByRole('radiogroup', { name: 'Reason (required)' })).toHaveAttribute('aria-invalid', 'true')
  })

  it('turns the counter red past the limit but still sends, then shows the server message', async () => {
    const user = userEvent.setup()
    const onConfirm = vi.fn()
    const { rerender } = render(<CloseDialog sending={false} error={null} onConfirm={onConfirm} onCancel={vi.fn()} />)

    await user.click(screen.getByRole('radio', { name: 'Duplicate — another incident covers it' }))
    fireEvent.change(screen.getByRole('textbox', { name: 'Note (optional)' }), { target: { value: 'x'.repeat(NOTE_MAX + 1) } })
    const counter = screen.getByText(`${NOTE_MAX + 1} / ${NOTE_MAX}`)
    expect(counter).toHaveClass('over')
    await user.click(screen.getByRole('button', { name: 'Close incident' }))
    expect(onConfirm).toHaveBeenCalledWith({ reason: 'duplicate', note: 'x'.repeat(NOTE_MAX + 1) })

    rerender(
      <CloseDialog sending={false} error="The note can be at most 500 characters." onConfirm={onConfirm} onCancel={vi.fn()} />,
    )
    expect(screen.getByText('The note can be at most 500 characters.')).toBeInTheDocument()
  })

  it('shows Closing… while sending', () => {
    render(<CloseDialog sending error={null} onConfirm={vi.fn()} onCancel={vi.fn()} />)
    expect(screen.getByRole('button', { name: 'Closing…' })).toHaveAttribute('aria-disabled', 'true')
  })
})

describe('ReopenDialog', () => {
  it('confirms reopening', async () => {
    const user = userEvent.setup()
    const onConfirm = vi.fn()
    render(<ReopenDialog sending={false} error={null} onConfirm={onConfirm} onCancel={vi.fn()} />)

    expect(screen.getByRole('dialog', { name: 'Reopen this incident?' })).toHaveTextContent(
      'It can receive new reports again.',
    )
    await user.click(screen.getByRole('button', { name: 'Reopen' }))
    expect(onConfirm).toHaveBeenCalled()
  })
})
