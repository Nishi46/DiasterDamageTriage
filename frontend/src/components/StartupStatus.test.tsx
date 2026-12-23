import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { installMatchMedia } from '../test/matchMedia'
import { StartupStatus } from './StartupStatus'

describe('StartupStatus', () => {
  it('shows the loading line in a polite live region', () => {
    installMatchMedia(false)
    render(<StartupStatus status="loading" onRetry={vi.fn()} />)

    const region = screen.getByRole('status')
    expect(region).toHaveAttribute('aria-live', 'polite')
    expect(region).toHaveTextContent('Getting things ready…')
    expect(region).not.toHaveTextContent('taking longer')
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('adds the slow message after 8 s', () => {
    installMatchMedia(false)
    render(<StartupStatus status="slow" onRetry={vi.fn()} />)

    expect(screen.getByRole('status')).toHaveTextContent(
      'Getting things ready…This is taking longer than usual. The demo server is waking up, which can take up to a minute.',
    )
  })

  it('shows the failed state with a Try again primary button', async () => {
    const onRetry = vi.fn()
    const { container } = render(<StartupStatus status="failed" onRetry={onRetry} />)

    expect(screen.getByText("Couldn't reach the report service.")).toBeInTheDocument()
    expect(container.querySelector('svg.lucide-cloud-off')).not.toBeNull()
    const button = screen.getByRole('button', { name: 'Try again' })
    expect(button).toHaveClass('primary')
    await userEvent.click(button)
    expect(onRetry).toHaveBeenCalledTimes(1)
  })
})
