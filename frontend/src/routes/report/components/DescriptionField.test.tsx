import { fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { describe, expect, it } from 'vitest'
import { DescriptionField } from './DescriptionField'

function Harness({ initial = '', error }: { initial?: string; error?: string }) {
  const [value, setValue] = useState(initial)
  return <DescriptionField value={value} onChange={setValue} maxLength={2000} error={error} />
}

const field = () => screen.getByLabelText("What's damaged? (optional)")
const type = (length: number) => fireEvent.change(field(), { target: { value: 'a'.repeat(length) } })
const announcer = () => screen.getByRole('status')

describe('DescriptionField', () => {
  it('has a real label, the example placeholder and maxlength 2000', () => {
    render(<Harness />)
    expect(field()).toHaveAttribute('placeholder', 'e.g. Big tree down across Maple St near the school')
    expect(field()).toHaveAttribute('maxlength', '2000')
  })

  it('shows no counter at 1,799', () => {
    render(<Harness />)
    type(1799)
    expect(screen.queryByText(/\/ 2,000/)).not.toBeInTheDocument()
  })

  it('shows "1,850 / 2,000" at 1,850, linked to the field', () => {
    render(<Harness />)
    type(1850)
    expect(screen.getByText('1,850 / 2,000')).toBeInTheDocument()
    expect(field()).toHaveAccessibleDescription('1,850 / 2,000')
  })

  it('shows the limit copy at 2,000', () => {
    render(<Harness />)
    type(2000)
    expect(screen.getByText("That's the limit.", { selector: 'p:not([role])' })).toBeInTheDocument()
  })

  it('announces only at the thresholds', () => {
    render(<Harness />)
    type(1700)
    expect(announcer()).toHaveTextContent('')
    type(1800)
    expect(announcer()).toHaveTextContent('1,800 of 2,000 characters used.')
    type(1900)
    expect(announcer()).toHaveTextContent('1,800 of 2,000 characters used.')
    type(2000)
    expect(announcer()).toHaveTextContent("That's the limit.")
  })

  it('marks a server error on the field', () => {
    render(<Harness error="Add a photo or a description." />)
    expect(field()).toHaveAttribute('aria-invalid', 'true')
    expect(field()).toHaveAccessibleDescription('Add a photo or a description.')
  })
})
