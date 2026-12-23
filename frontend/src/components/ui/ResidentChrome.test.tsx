import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { PrototypeFooter, ResidentChrome, ResidentHeader } from './ResidentChrome'

describe('ResidentHeader', () => {
  it('names the service and the town', () => {
    render(<ResidentHeader townName="Pleasanton" />)

    expect(screen.getByRole('banner')).toHaveTextContent('Storm Damage Reports · Pleasanton')
  })

  it('shows no town while the settings load', () => {
    render(<ResidentHeader />)

    expect(screen.getByRole('banner').textContent).toBe('Storm Damage Reports')
  })
})

describe('PrototypeFooter', () => {
  it('shows the exact prototype text with the town name', () => {
    render(<PrototypeFooter townName="Pleasanton" />)

    expect(screen.getByRole('contentinfo').textContent).toBe(
      'Portfolio prototype · not operated by Pleasanton · reports are not monitored',
    )
  })

  it('still says it is a prototype before the town is known', () => {
    render(<PrototypeFooter />)

    expect(screen.getByRole('contentinfo').textContent).toBe('Portfolio prototype · reports are not monitored')
  })
})

describe('ResidentChrome', () => {
  it('puts the page between the header and the footer', () => {
    render(
      <ResidentChrome townName="Pleasanton">
        <h1>Report storm damage</h1>
      </ResidentChrome>,
    )

    const main = screen.getByRole('main')
    expect(main).toContainElement(screen.getByRole('heading', { name: 'Report storm damage' }))
    expect(screen.getByRole('banner')).toHaveTextContent('Pleasanton')
    expect(screen.getByRole('contentinfo')).toHaveTextContent('not operated by Pleasanton')
  })
})
