import { act, render, renderHook, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { useReducedMotion } from '../../hooks/useReducedMotion'
import { installMatchMedia } from '../../test/matchMedia'
import { Spinner } from './Spinner'

describe('Spinner', () => {
  it('shows a rotating loader icon and its label', () => {
    installMatchMedia(false)
    const { container } = render(<Spinner label="Getting things ready…" />)

    expect(screen.getByText('Getting things ready…')).toBeInTheDocument()
    const svg = container.querySelector('svg')
    expect(svg).toHaveClass('lucide-loader-circle', 'spin')
    expect(svg).toHaveAttribute('aria-hidden', 'true')
  })

  it('shows a static ellipsis under reduced motion, with the same label', () => {
    installMatchMedia(true)
    const { container } = render(<Spinner label="Getting things ready…" />)

    expect(screen.getByText('Getting things ready…')).toBeInTheDocument()
    const svg = container.querySelector('svg')
    expect(svg).toHaveClass('lucide-ellipsis')
    expect(svg).not.toHaveClass('spin')
  })

  it('renders only the icon when there is no label', () => {
    installMatchMedia(false)
    const { container } = render(<Spinner />)

    expect(container.textContent).toBe('')
    expect(container.querySelector('svg')).not.toBeNull()
  })
})

describe('useReducedMotion', () => {
  it('reacts to a change of the media query', () => {
    const media = installMatchMedia(false)
    const { result } = renderHook(() => useReducedMotion())
    expect(result.current).toBe(false)

    act(() => media.setMatches(true))
    expect(result.current).toBe(true)
  })

  it('is false when matchMedia is not available', () => {
    const { result } = renderHook(() => useReducedMotion())
    expect(result.current).toBe(false)
  })
})
