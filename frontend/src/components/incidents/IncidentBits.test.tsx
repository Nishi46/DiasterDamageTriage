import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { DamageTypeLabel, EmergencyFlag, LocationText, PriorityBadge } from './IncidentBits'

describe('PriorityBadge', () => {
  it.each([
    [82, 'high', 'High'],
    [55, 'medium', 'Medium'],
    [18, 'low', 'Low'],
  ] as const)('shows %s with the word %s', (priority, band, word) => {
    const { container } = render(<PriorityBadge priority={priority} band={band} />)
    const badge = container.firstElementChild as HTMLElement

    expect(badge).toHaveTextContent(String(priority))
    expect(badge).toHaveTextContent(word)
    expect(badge.className).toContain(`band-${band}`)
  })

  it('shows "…" and "Not ranked" when priority is null', () => {
    const { container } = render(<PriorityBadge priority={null} band={null} />)
    const badge = container.firstElementChild as HTMLElement

    expect(badge).toHaveTextContent('…')
    expect(badge).toHaveTextContent('Not ranked')
    expect(badge.className).toContain('band-none')
  })

  it('never says "(capped)"', () => {
    const { container } = render(<PriorityBadge priority={100} band="high" />)
    expect(container).not.toHaveTextContent('capped')
  })
})

describe('DamageTypeLabel', () => {
  it.each([
    ['fallen_tree', 'Fallen tree'],
    ['flooding', 'Flooding'],
    ['road_damage', 'Road damage'],
    ['downed_line', 'Downed line or pole'],
    [null, 'Unclassified'],
  ] as const)('%s → %s', (type, label) => {
    render(<DamageTypeLabel type={type} />)
    expect(screen.getByText(label)).toBeInTheDocument()
  })
})

describe('EmergencyFlag', () => {
  it('reads "May be an emergency"', () => {
    render(<EmergencyFlag />)
    expect(screen.getByText('May be an emergency')).toBeInTheDocument()
  })
})

describe('LocationText', () => {
  it.each([
    ['gps', 12, '±12 m · GPS'],
    ['exif', 50, '±50 m · from photo'],
    ['manual', 30, '±30 m · pin placed'],
    ['landmark', 120, '±120 m · landmark'],
  ] as const)('%s', (source, radius, text) => {
    render(<LocationText source={source} radiusM={radius} located />)
    expect(screen.getByText(text)).toBeInTheDocument()
  })

  it('shows "Location unknown" with the MapPinOff icon', () => {
    const { container } = render(<LocationText source="none" radiusM={null} located={false} />)
    expect(screen.getByText('Location unknown')).toBeInTheDocument()
    expect(container.querySelector('svg')).toHaveClass('lucide-map-pin-off')
  })
})
