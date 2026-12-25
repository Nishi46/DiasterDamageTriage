import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { EmergencyNotice } from './EmergencyNotice'

describe('EmergencyNotice (dispatcher)', () => {
  it('is an alert with the 911 text, a tel: link and the provenance line', () => {
    render(<EmergencyNotice />)

    const alert = screen.getByRole('alert')
    expect(alert).toHaveTextContent('A report says people may be in danger. Call 911 if anyone is at risk.')
    expect(alert).toHaveTextContent("This was read from the report by a model. It doesn't change the priority.")
    expect(screen.getByRole('link', { name: 'Call 911' })).toHaveAttribute('href', 'tel:911')
  })

  it('stays the same element across re-renders, so it is announced once', () => {
    const { rerender } = render(<EmergencyNotice />)
    const first = screen.getByRole('alert')

    rerender(<EmergencyNotice />)

    expect(screen.getAllByRole('alert')).toHaveLength(1)
    expect(screen.getByRole('alert')).toBe(first)
  })

  it('has no dismiss button', () => {
    render(<EmergencyNotice />)
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })
})
