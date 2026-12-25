import { act, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { vi } from 'vitest'
import { TOAST_DURATION_MS, ToastProvider } from './Toast'
import { useToast, type ToastInput } from './useToast'

function Trigger({ toast }: { toast: ToastInput }) {
  const { show } = useToast()
  return (
    <button type="button" onClick={() => show(toast)}>
      Show
    </button>
  )
}

function renderToast(toast: ToastInput) {
  render(
    <MemoryRouter>
      <ToastProvider>
        <Trigger toast={toast} />
      </ToastProvider>
    </MemoryRouter>,
  )
  act(() => screen.getByRole('button', { name: 'Show' }).click())
}

beforeEach(() => {
  vi.useFakeTimers()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('Toast', () => {
  it('announces toasts in one polite live region', () => {
    renderToast({ message: 'Incident closed' })

    const region = screen.getByRole('status')
    expect(region).toHaveAttribute('aria-live', 'polite')
    expect(region).toHaveTextContent('Incident closed')
  })

  it('removes a plain toast after the duration', () => {
    renderToast({ message: 'Incident closed' })

    act(() => vi.advanceTimersByTime(TOAST_DURATION_MS - 1))
    expect(screen.getByText('Incident closed')).toBeInTheDocument()
    act(() => vi.advanceTimersByTime(1))
    expect(screen.queryByText('Incident closed')).not.toBeInTheDocument()
  })

  it('keeps a plain toast while it is hovered or focused, then finishes the time left', () => {
    renderToast({ message: 'Incident closed' })
    const toast = screen.getByText('Incident closed').closest('li') as HTMLElement

    act(() => vi.advanceTimersByTime(TOAST_DURATION_MS / 2))
    fireEvent.mouseEnter(toast)
    act(() => vi.advanceTimersByTime(TOAST_DURATION_MS * 2))
    expect(screen.getByText('Incident closed')).toBeInTheDocument()

    fireEvent.mouseLeave(toast)
    act(() => vi.advanceTimersByTime(TOAST_DURATION_MS / 2))
    expect(screen.queryByText('Incident closed')).not.toBeInTheDocument()
  })

  it('pauses on focus too', () => {
    renderToast({ message: 'Incident reopened' })
    const dismiss = screen.getByRole('button', { name: 'Dismiss' })

    fireEvent.focus(dismiss)
    act(() => vi.advanceTimersByTime(TOAST_DURATION_MS * 2))
    expect(screen.getByText('Incident reopened')).toBeInTheDocument()
  })

  it('keeps a toast with a link until it is dismissed', () => {
    renderToast({ message: 'Split 2 reports into a new incident', link: { to: '/dispatch/incident?id=n', label: 'Open new incident' } })

    act(() => vi.advanceTimersByTime(TOAST_DURATION_MS * 10))
    expect(screen.getByRole('link', { name: 'Open new incident' })).toHaveAttribute('href', '/dispatch/incident?id=n')

    act(() => screen.getByRole('button', { name: 'Dismiss' }).click())
    expect(screen.queryByText('Split 2 reports into a new incident')).not.toBeInTheDocument()
  })

  it('dismisses a focused toast with Esc', () => {
    renderToast({ message: 'Restored incident 77d…', link: { to: '/dispatch/incident?id=77d', label: 'Open' } })

    fireEvent.keyDown(screen.getByRole('link', { name: 'Open' }), { key: 'Escape' })
    expect(screen.queryByText('Restored incident 77d…')).not.toBeInTheDocument()
  })
})
