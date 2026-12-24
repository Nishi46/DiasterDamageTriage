import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { formatClockTime } from '../../lib/incidentLabels'
import type { StreamState } from '../../types/incident'
import { ConnectionIndicator } from './ConnectionIndicator'
import { DispatchHeader } from './DispatchHeader'

const LAST_DATA_AT = Date.parse('2026-12-24T14:32:00Z')

function indicator(state: StreamState, onReconnect = vi.fn()) {
  return <ConnectionIndicator state={state} lastDataAt={LAST_DATA_AT} onReconnect={onReconnect} />
}

function iconOf(text: string): string | null | undefined {
  return screen.getByText(text).closest('[data-connection]')?.querySelector('svg')?.getAttribute('class')
}

describe('ConnectionIndicator', () => {
  it('Live shows the Radio icon and the word', () => {
    render(indicator('live'))

    expect(screen.getByText('Live')).toBeInTheDocument()
    expect(iconOf('Live')).toContain('lucide-radio')
    expect(screen.queryByRole('button', { name: 'Reconnect' })).not.toBeInTheDocument()
  })

  it('Reconnecting shows the RefreshCw icon and the word', () => {
    render(indicator('reconnecting'))

    expect(screen.getByText('Reconnecting…')).toBeInTheDocument()
    expect(iconOf('Reconnecting…')).toContain('lucide-refresh-cw')
  })

  it('Offline shows the time of the last data, the CloudOff icon and a Reconnect button', async () => {
    const onReconnect = vi.fn()
    render(indicator('offline', onReconnect))

    const text = `Offline · data from ${formatClockTime(LAST_DATA_AT)}`
    expect(screen.getByText(text)).toBeInTheDocument()
    expect(iconOf(text)).toContain('lucide-cloud-off')
    await userEvent.click(screen.getByRole('button', { name: 'Reconnect' }))
    expect(onReconnect).toHaveBeenCalledTimes(1)
  })

  it('Offline before any data leaves the time out', () => {
    render(<ConnectionIndicator state="offline" lastDataAt={null} onReconnect={() => {}} />)

    expect(screen.getByText('Offline')).toBeInTheDocument()
  })

  it('Connecting shows a neutral word until the first open', () => {
    render(indicator('connecting'))

    expect(screen.getByText('Connecting…')).toBeInTheDocument()
  })

  it('does not announce the first Live, then announces each change politely', () => {
    const { rerender } = render(indicator('connecting'))
    const status = screen.getByRole('status')
    expect(status).toHaveAttribute('aria-live', 'polite')

    rerender(indicator('live'))
    expect(status).toHaveTextContent('')

    rerender(indicator('reconnecting'))
    expect(status).toHaveTextContent('Connection lost. Reconnecting…')

    rerender(indicator('offline'))
    expect(status).toHaveTextContent(`Offline. Showing data from ${formatClockTime(LAST_DATA_AT)}.`)

    rerender(indicator('live'))
    expect(status).toHaveTextContent('Live again.')
  })

  it('a later update of the data time alone is not announced', () => {
    const { rerender } = render(indicator('offline'))
    const status = screen.getByRole('status')

    rerender(<ConnectionIndicator state="offline" lastDataAt={LAST_DATA_AT + 60_000} onReconnect={() => {}} />)

    expect(status).toHaveTextContent('')
  })
})

describe('DispatchHeader', () => {
  it('shows the title and its slots', () => {
    render(
      <DispatchHeader
        title="Damage Triage · Pleasanton"
        connection={<span>conn</span>}
        queue={<span>queue</span>}
        replayChip={<span>replay</span>}
        user={<span>user</span>}
      />,
    )

    expect(screen.getByRole('banner')).toHaveTextContent('Damage Triage · Pleasanton')
    for (const slot of ['conn', 'queue', 'replay', 'user']) expect(screen.getByText(slot)).toBeInTheDocument()
  })
})
