import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { PriorityReasons } from './PriorityReasons'

const rows = () => screen.getAllByRole('row').map((row) => row.textContent ?? '')

describe('PriorityReasons', () => {
  it('lists each reason with signed points and the total', () => {
    render(
      <PriorityReasons
        priority={55}
        capped={false}
        reasons={[
          { code: 'A', label: 'Road is blocked', points: 30 },
          { code: 'B', label: 'Fallen tree', points: 25 },
        ]}
      />,
    )
    expect(rows()).toEqual(['Road is blocked+30', 'Fallen tree+25', 'Priority55'])
  })

  it('shows the capped total', () => {
    render(
      <PriorityReasons
        priority={100}
        capped
        reasons={[
          { code: 'A', label: 'Live wire', points: 60 },
          { code: 'B', label: 'Road is blocked', points: 52 },
        ]}
      />,
    )
    expect(screen.getByText('100 (capped from 112)')).toBeInTheDocument()
  })

  it('shows an informational reason as 0, never +0, in the secondary style', () => {
    render(<PriorityReasons priority={25} capped={false} reasons={[{ code: 'ONE', label: 'Based on 1 report', points: 0 }]} />)
    const cell = within(screen.getAllByRole('row')[0]).getByText('0')
    expect(cell).toHaveClass('informational')
    expect(screen.queryByText('+0')).not.toBeInTheDocument()
  })

  it('shows the not-ranked line and no table', () => {
    render(<PriorityReasons priority={null} capped={false} reasons={[]} unrankedText="Not ranked yet — this incident has no damage type." />)
    expect(screen.getByText('Not ranked yet — this incident has no damage type.')).toBeInTheDocument()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
  })

  it('defaults to the short not-ranked line', () => {
    render(<PriorityReasons priority={null} capped={false} reasons={[]} />)
    expect(screen.getByText('Not ranked yet.')).toBeInTheDocument()
  })
})
