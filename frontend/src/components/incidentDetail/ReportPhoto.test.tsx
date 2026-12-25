import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { ReportPhoto } from './ReportPhoto'

const URL = '/api/v1/report/photo?report_id=r2'
const ALT = 'Photo from report 2, sent at 14:05: Tree blocking Main St.'

describe('ReportPhoto', () => {
  it('is a lazy image with the alt text, opening the full photo in a new tab', () => {
    render(<ReportPhoto url={URL} alt={ALT} />)

    const image = screen.getByRole('img', { name: ALT })
    expect(image).toHaveAttribute('src', URL)
    expect(image).toHaveAttribute('loading', 'lazy')
    const link = image.closest('a')
    expect(link).toHaveAttribute('href', URL)
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
  })

  it('shows "Photo unavailable" when the image fails to load (D14: one state for any failure)', () => {
    render(<ReportPhoto url={URL} alt={ALT} />)

    fireEvent.error(screen.getByRole('img', { name: ALT }))

    expect(screen.getByText('Photo unavailable')).toBeInTheDocument()
    expect(screen.queryByRole('img', { name: ALT })).not.toBeInTheDocument()
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
  })
})
