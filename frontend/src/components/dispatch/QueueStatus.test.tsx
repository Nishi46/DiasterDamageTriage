import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { formatClockTime } from '../../lib/incidentLabels'
import type { QueueStats } from '../../types/incident'
import { PausedBanner } from './PausedBanner'
import { QueueBadge } from './QueueBadge'

function stats(overrides: Partial<QueueStats> = {}): QueueStats {
  return {
    pending: 0,
    processing: 0,
    done: 120,
    failed: 0,
    extractionPaused: false,
    reason: null,
    resumesAt: null,
    ...overrides,
  }
}

describe('QueueBadge', () => {
  it('shows "…" before the first stats', () => {
    render(<QueueBadge stats={null} />)
    expect(screen.getByTestId('queue-badge')).toHaveTextContent('…')
    expect(screen.getByTestId('queue-badge')).toHaveAccessibleName('Queue: waiting for the first counts')
  })

  it('says the counts are unavailable while offline instead of waiting for the first ones', () => {
    render(<QueueBadge stats={null} offline />)
    expect(screen.getByTestId('queue-badge')).toHaveTextContent('…')
    expect(screen.getByTestId('queue-badge')).toHaveAccessibleName('Queue: counts unavailable while offline')
  })

  it.each([
    [{ pending: 3, failed: 2 }, '3 waiting · 2 failed'],
    [{ pending: 0, failed: 2 }, 'Nothing waiting · 2 failed'],
    [{ pending: 3, failed: 0 }, '3 waiting'],
    [{ pending: 0, failed: 0 }, 'All reports processed'],
    [{ pending: 0, processing: 1, failed: 0 }, 'Nothing waiting'],
  ])('%o reads "%s"', (counts, text) => {
    render(<QueueBadge stats={stats(counts)} />)
    expect(screen.getByTestId('queue-badge')).toHaveTextContent(text)
  })

  it('shows the failed count in the danger style only when there are failures', () => {
    const { rerender } = render(<QueueBadge stats={stats({ pending: 3, failed: 2 })} />)
    expect(screen.getByText('2 failed')).toHaveAttribute('data-tone', 'danger')

    rerender(<QueueBadge stats={stats({ pending: 3, failed: 0 })} />)
    expect(screen.queryByText(/failed/)).not.toBeInTheDocument()
  })
})

describe('PausedBanner', () => {
  it('is hidden when extraction is not paused', () => {
    render(<PausedBanner stats={stats()} />)
    expect(screen.queryByText(/Extraction is/)).not.toBeInTheDocument()
  })

  it('is hidden before the first stats', () => {
    render(<PausedBanner stats={null} />)
    expect(screen.queryByText(/Extraction is/)).not.toBeInTheDocument()
  })

  it('shows the daily-limit copy with the local resume time when resumes_at is set', () => {
    const resumesAt = '2026-12-24T17:00:00Z'
    render(<PausedBanner stats={stats({ extractionPaused: true, reason: 'daily_budget', resumesAt })} />)

    expect(
      screen.getByText(
        'Extraction is paused: daily model limit reached. Reports are saved and will be processed when it ' +
          `resumes (about ${formatClockTime(resumesAt)}).`,
      ),
    ).toBeInTheDocument()
  })

  it('leaves the time out without resumes_at', () => {
    render(<PausedBanner stats={stats({ extractionPaused: true, reason: 'daily_budget' })} />)

    expect(
      screen.getByText(
        'Extraction is paused: daily model limit reached. Reports are saved and will be processed when it resumes.',
      ),
    ).toBeInTheDocument()
  })

  // Week-2 review: a storm hits per-minute limits often; a banner for each would flicker.
  it('stays hidden for a per-minute rate-limit pause', () => {
    render(<PausedBanner stats={stats({ extractionPaused: true, reason: 'rate_limit', resumesAt: '2026-12-24T17:00:00Z' })} />)
    expect(screen.queryByText(/Extraction is/)).not.toBeInTheDocument()
  })

  it('stays hidden for an unknown or missing reason', () => {
    const { rerender } = render(
      <PausedBanner stats={stats({ extractionPaused: true, reason: 'something_new' as QueueStats['reason'] })} />,
    )
    expect(screen.queryByText(/Extraction is/)).not.toBeInTheDocument()

    rerender(<PausedBanner stats={stats({ extractionPaused: true, reason: null })} />)
    expect(screen.queryByText(/Extraction is/)).not.toBeInTheDocument()
  })

  it('keeps a polite live region mounted so the banner appearing is announced', () => {
    const { rerender } = render(<PausedBanner stats={stats()} />)
    const region = screen.getByRole('status')

    rerender(<PausedBanner stats={stats({ extractionPaused: true, reason: 'daily_budget' })} />)

    expect(region).toHaveTextContent('Extraction is paused')
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })
})
