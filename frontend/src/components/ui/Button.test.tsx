import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Camera } from 'lucide-react'
import { describe, expect, it, vi } from 'vitest'
import { Button } from './Button'

describe('Button', () => {
  it('renders a type="button" primary button by default and fires onClick', async () => {
    const onClick = vi.fn()
    render(<Button onClick={onClick}>Send report</Button>)

    const button = screen.getByRole('button', { name: 'Send report' })
    expect(button).toHaveAttribute('type', 'button')
    expect(button).toHaveClass('primary', 'sizeDefault')
    await userEvent.click(button)
    expect(onClick).toHaveBeenCalledTimes(1)
  })

  it('applies the variant and size classes', () => {
    render(
      <>
        <Button variant="secondary" size="lg">
          A
        </Button>
        <Button variant="text">B</Button>
        <Button variant="danger-text">C</Button>
      </>,
    )

    expect(screen.getByRole('button', { name: 'A' })).toHaveClass('secondary', 'sizeLg')
    expect(screen.getByRole('button', { name: 'B' })).toHaveClass('text')
    expect(screen.getByRole('button', { name: 'C' })).toHaveClass('dangerText')
  })

  it('an ariaDisabled button stays focusable, never gets disabled, and swallows clicks', async () => {
    const onClick = vi.fn()
    const onBlockedClick = vi.fn()
    render(
      <Button ariaDisabled onClick={onClick} onBlockedClick={onBlockedClick}>
        Send report
      </Button>,
    )

    const button = screen.getByRole('button', { name: 'Send report' })
    expect(button).toHaveAttribute('aria-disabled', 'true')
    expect(button).not.toHaveAttribute('disabled')
    await userEvent.tab()
    expect(button).toHaveFocus()

    await userEvent.click(button)
    await userEvent.keyboard('{Enter}')
    expect(onClick).not.toHaveBeenCalled()
    expect(onBlockedClick).toHaveBeenCalledTimes(2)
  })

  it('an ariaDisabled submit button does not submit its form', async () => {
    const onSubmit = vi.fn((event: React.FormEvent) => event.preventDefault())
    render(
      <form onSubmit={onSubmit}>
        <Button type="submit" ariaDisabled>
          Send
        </Button>
      </form>,
    )

    await userEvent.click(screen.getByRole('button', { name: 'Send' }))
    expect(onSubmit).not.toHaveBeenCalled()
  })

  it('busy sets aria-busy', () => {
    render(<Button busy>Sending…</Button>)

    expect(screen.getByRole('button', { name: 'Sending…' })).toHaveAttribute('aria-busy', 'true')
  })

  it('renders an optional icon hidden from assistive tech', () => {
    render(<Button icon={Camera}>Add a photo</Button>)

    const button = screen.getByRole('button', { name: 'Add a photo' })
    const svg = button.querySelector('svg')
    expect(svg).not.toBeNull()
    expect(svg).toHaveAttribute('aria-hidden', 'true')
  })
})
