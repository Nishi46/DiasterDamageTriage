import { act, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { BANNER_COLLAPSE_SCROLL_PX, EMERGENCY_NOTICE_TEXT, EmergencyBanner, EmergencyNotice } from './EmergencyNotice'

describe('EmergencyNotice', () => {
  it('shows the full notice text and a tel:911 link', () => {
    render(<EmergencyNotice />)
    expect(screen.getByText(EMERGENCY_NOTICE_TEXT)).toBeInTheDocument()
    expect(EMERGENCY_NOTICE_TEXT).toBe(
      'If anyone is hurt, or a power line is down on a person, car or building, call 911 now. This form is not watched as an emergency line.',
    )
    expect(screen.getByRole('link', { name: 'Call 911' })).toHaveAttribute('href', 'tel:911')
  })

  it('is not an alert', () => {
    render(<EmergencyNotice />)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })
})

describe('EmergencyBanner', () => {
  it('is an alert with a tel:911 button and does not take focus', () => {
    render(
      <>
        <button type="button">Before</button>
        <EmergencyBanner />
      </>,
    )
    const alert = screen.getByRole('alert')
    expect(alert).toHaveTextContent("This may be an emergency. Call 911 now. Don't wait for this report to be reviewed.")
    expect(screen.getByRole('link', { name: 'Call 911' })).toHaveAttribute('href', 'tel:911')
    expect(document.body).toHaveFocus()
  })

  it('sets scroll-padding-top while shown and removes it afterwards', () => {
    Object.defineProperty(HTMLElement.prototype, 'offsetHeight', { configurable: true, get: () => 120 })
    const { unmount } = render(<EmergencyBanner />)
    expect(document.documentElement.style.scrollPaddingTop).toBe('120px')
    unmount()
    expect(document.documentElement.style.scrollPaddingTop).toBe('')
    // jsdom has no layout; put the prototype back as it was.
    Reflect.deleteProperty(HTMLElement.prototype, 'offsetHeight')
  })

  it('collapses to "Possible emergency" after scrolling past --space-12 and expands at the top', () => {
    render(<EmergencyBanner />)
    act(() => {
      window.scrollY = BANNER_COLLAPSE_SCROLL_PX + 1
      window.dispatchEvent(new Event('scroll'))
    })
    expect(screen.getByRole('alert')).toHaveTextContent('Possible emergency')
    expect(screen.getByRole('link', { name: 'Call 911' })).toBeInTheDocument()
    act(() => {
      window.scrollY = 0
      window.dispatchEvent(new Event('scroll'))
    })
    expect(screen.getByRole('alert')).toHaveTextContent('This may be an emergency.')
  })
})
