import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { SendBar, type SendBarProps } from './SendBar'

function setup(props: Partial<SendBarProps> = {}) {
  const onSend = vi.fn()
  const onFocusPhoto = vi.fn()
  render(<SendBar label="Send report" hint={null} ariaDisabled={false} busy={false} onSend={onSend} onFocusPhoto={onFocusPhoto} {...props} />)
  return { onSend, onFocusPhoto, button: screen.getByRole('button') }
}

describe('SendBar', () => {
  it('with no content: aria-disabled, the hint is linked, and a tap asks to focus the photo', async () => {
    const { button, onSend, onFocusPhoto } = setup({ hint: 'needContent', ariaDisabled: true })
    expect(button).toHaveAttribute('aria-disabled', 'true')
    expect(button).not.toHaveAttribute('disabled')
    expect(button).toHaveAccessibleDescription('Add a photo or a description to send.')
    await userEvent.click(button)
    expect(onFocusPhoto).toHaveBeenCalled()
    expect(onSend).not.toHaveBeenCalled()
  })

  it('while the photo prepares: aria-disabled, the wait hint in a polite region, focus stays on the button', async () => {
    const { button, onFocusPhoto } = setup({ hint: 'photoPreparing', ariaDisabled: true })
    const hint = screen.getByText('Wait for the photo to finish…')
    expect(hint).toHaveAttribute('aria-live', 'polite')
    await userEvent.click(button)
    expect(onFocusPhoto).not.toHaveBeenCalled()
    expect(button).toHaveFocus()
  })

  it('ready: sends on click', async () => {
    const { button, onSend } = setup()
    expect(button).not.toHaveAttribute('aria-disabled')
    await userEvent.click(button)
    expect(onSend).toHaveBeenCalledTimes(1)
  })

  it.each(['Send report', 'Sending…', 'Try again'])('shows the label "%s"', (label) => {
    setup({ label })
    expect(screen.getByRole('button', { name: label })).toBeInTheDocument()
  })

  it('busy sets aria-busy', () => {
    const { button } = setup({ label: 'Sending…', busy: true, ariaDisabled: true })
    expect(button).toHaveAttribute('aria-busy', 'true')
  })

  it('reserves its height with scroll-padding-bottom and removes it on unmount', () => {
    const { unmount } = render(
      <SendBar label="Send report" hint={null} ariaDisabled={false} busy={false} onSend={vi.fn()} onFocusPhoto={vi.fn()} />,
    )
    expect(document.documentElement.style.scrollPaddingBottom).toBe('0px')
    unmount()
    expect(document.documentElement.style.scrollPaddingBottom).toBe('')
  })
})
