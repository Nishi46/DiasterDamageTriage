import { render, screen } from '@testing-library/react'
import { WifiOff } from 'lucide-react'
import { describe, expect, it } from 'vitest'
import { StatusLine, type StatusTone } from './StatusLine'

const DEFAULT_ICONS: Record<StatusTone, string> = {
  success: 'lucide-circle-check',
  warning: 'lucide-triangle-alert',
  neutral: 'lucide-info',
  danger: 'lucide-circle-alert',
}

describe('StatusLine', () => {
  it.each(Object.entries(DEFAULT_ICONS))('the %s tone renders its icon and its text', (tone, iconClass) => {
    const { container } = render(<StatusLine tone={tone as StatusTone}>Something happened</StatusLine>)

    expect(screen.getByText('Something happened')).toBeInTheDocument()
    const line = container.firstElementChild
    expect(line).toHaveClass('statusLine', tone)
    const svg = container.querySelector('svg')
    expect(svg).toHaveClass(iconClass)
    expect(svg).toHaveAttribute('aria-hidden', 'true')
  })

  it('takes a different icon', () => {
    const { container } = render(
      <StatusLine tone="neutral" icon={WifiOff}>
        You&apos;re offline.
      </StatusLine>,
    )

    expect(container.querySelector('svg')).toHaveClass('lucide-wifi-off')
  })

  it('is a polite live region only when asked', () => {
    const { rerender } = render(<StatusLine tone="neutral">Waiting</StatusLine>)
    expect(screen.queryByRole('status')).not.toBeInTheDocument()

    rerender(
      <StatusLine tone="neutral" live="polite">
        Waiting
      </StatusLine>,
    )
    const region = screen.getByRole('status')
    expect(region).toHaveAttribute('aria-live', 'polite')
    expect(region).toHaveTextContent('Waiting')
  })

  it('renders an action slot', () => {
    render(
      <StatusLine tone="warning" action={<button type="button">Try again</button>}>
        Couldn&apos;t send.
      </StatusLine>,
    )

    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })
})
