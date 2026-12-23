import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { ErrorSummary } from './ErrorSummary'

const items = [
  { fieldId: 'photo', message: 'We couldn’t read that photo.' },
  { fieldId: 'text', message: 'Add a photo or a description.' },
]

describe('ErrorSummary', () => {
  it('receives focus when it appears, without role="alert"', () => {
    render(<ErrorSummary items={items} />)

    const summary = screen.getByRole('region', { name: 'There is a problem' })
    expect(summary).toHaveFocus()
    expect(summary).toHaveAttribute('tabindex', '-1')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('uses a custom title', () => {
    render(<ErrorSummary title="Check your report" items={items} />)

    expect(screen.getByRole('heading', { name: 'Check your report' })).toBeInTheDocument()
  })

  it('links each item to its field, and clicking focuses the field', async () => {
    render(
      <>
        <ErrorSummary items={items} />
        <textarea id="text" aria-label="What's damaged?" />
      </>,
    )

    const link = screen.getByRole('link', { name: 'Add a photo or a description.' })
    expect(link).toHaveAttribute('href', '#text')
    await userEvent.click(link)
    expect(screen.getByRole('textbox', { name: "What's damaged?" })).toHaveFocus()
  })

  it('renders nothing with no items', () => {
    const { container } = render(<ErrorSummary items={[]} />)

    expect(container).toBeEmptyDOMElement()
  })

  it('takes focus again when focusKey changes', () => {
    const { rerender } = render(
      <>
        <ErrorSummary items={items} focusKey={1} />
        <button type="button">Send</button>
      </>,
    )
    screen.getByRole('button', { name: 'Send' }).focus()

    rerender(
      <>
        <ErrorSummary items={items} focusKey={2} />
        <button type="button">Send</button>
      </>,
    )
    expect(screen.getByRole('region', { name: 'There is a problem' })).toHaveFocus()
  })
})
