import { act, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useRef, useState } from 'react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { Dialog } from './Dialog'
import { ToastProvider } from './Toast'
import { useToast } from './useToast'

function Harness({ onClose = vi.fn(), closeDisabled = false }: { onClose?: () => void; closeDisabled?: boolean }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <p>Page behind</p>
      <button type="button" onClick={() => setOpen(true)}>
        Open it
      </button>
      {open && (
        <Dialog
          title="Split 2 reports into a new incident?"
          closeDisabled={closeDisabled}
          onClose={() => {
            onClose()
            setOpen(false)
          }}
          footer={
            <>
              <button type="button">Cancel</button>
              <button type="button">Split into new incident</button>
            </>
          }
        >
          <p>These reports become their own incident.</p>
        </Dialog>
      )}
    </>
  )
}

describe('Dialog', () => {
  it('is a labelled modal whose title takes focus', async () => {
    const user = userEvent.setup()
    render(<Harness />)
    await user.click(screen.getByRole('button', { name: 'Open it' }))

    const dialog = screen.getByRole('dialog', { name: 'Split 2 reports into a new incident?' })
    expect(dialog).toHaveAttribute('aria-modal', 'true')
    const title = screen.getByRole('heading', { name: 'Split 2 reports into a new incident?' })
    expect(title).toHaveFocus()
    expect(title).toHaveAttribute('tabindex', '-1')
  })

  it('makes the page behind it inert while open', async () => {
    const user = userEvent.setup()
    const { container } = render(<Harness />)
    await user.click(screen.getByRole('button', { name: 'Open it' }))

    expect(container).toHaveAttribute('inert')
    await user.keyboard('{Escape}')
    expect(container).not.toHaveAttribute('inert')
  })

  it('keeps Tab inside the dialog, both ways', async () => {
    const user = userEvent.setup()
    render(<Harness />)
    await user.click(screen.getByRole('button', { name: 'Open it' }))

    await user.tab()
    expect(screen.getByRole('button', { name: 'Cancel' })).toHaveFocus()
    await user.tab()
    expect(screen.getByRole('button', { name: 'Split into new incident' })).toHaveFocus()
    await user.tab()
    expect(screen.getByRole('button', { name: 'Cancel' })).toHaveFocus()
    await user.tab({ shift: true })
    expect(screen.getByRole('button', { name: 'Split into new incident' })).toHaveFocus()
  })

  it('closes on Esc and returns focus to the button that opened it', async () => {
    const user = userEvent.setup()
    const onClose = vi.fn()
    render(<Harness onClose={onClose} />)
    const opener = screen.getByRole('button', { name: 'Open it' })
    await user.click(opener)

    await user.keyboard('{Escape}')

    expect(onClose).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(opener).toHaveFocus()
  })

  it('ignores Esc while closing is disabled (sending)', async () => {
    const user = userEvent.setup()
    const onClose = vi.fn()
    render(<Harness onClose={onClose} closeDisabled />)
    await user.click(screen.getByRole('button', { name: 'Open it' }))

    await user.keyboard('{Escape}')

    expect(onClose).not.toHaveBeenCalled()
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })

  // Safari and Firefox don't focus a button on click, so document.activeElement can't be trusted to name the opener.
  it('returns focus to the opener the caller passes, even when the click left focus elsewhere', () => {
    function WithOpener() {
      const [open, setOpen] = useState(false)
      const opener = useRef<HTMLButtonElement>(null)
      return (
        <>
          <input aria-label="Search" />
          <button ref={opener} type="button" onClick={() => setOpen(true)}>
            Close incident
          </button>
          {open && (
            <Dialog title="Close this incident?" opener={opener} onClose={() => setOpen(false)}>
              <p>Body</p>
            </Dialog>
          )}
        </>
      )
    }
    render(<WithOpener />)
    screen.getByRole('textbox', { name: 'Search' }).focus()
    fireEvent.click(screen.getByRole('button', { name: 'Close incident' }))

    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' })

    expect(screen.getByRole('button', { name: 'Close incident' })).toHaveFocus()
  })

  it.each([
    ['the page h1', true],
    ['main', false],
  ])('focuses %s when the opener is gone after closing', (_name, withHeading) => {
    function OpenerGoes() {
      const [open, setOpen] = useState(false)
      const [done, setDone] = useState(false)
      const opener = useRef<HTMLButtonElement>(null)
      return (
        <main>
          {withHeading && <h1>Fallen tree</h1>}
          {!done && (
            <button ref={opener} type="button" onClick={() => setOpen(true)}>
              Close incident
            </button>
          )}
          {open && (
            <Dialog
              title="Close this incident?"
              opener={opener}
              onClose={() => {
                setDone(true)
                setOpen(false)
              }}
            >
              <p>Body</p>
            </Dialog>
          )}
        </main>
      )
    }
    render(<OpenerGoes />)
    fireEvent.click(screen.getByRole('button', { name: 'Close incident' }))

    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' })

    const target = withHeading ? screen.getByRole('heading', { name: 'Fallen tree' }) : screen.getByRole('main')
    expect(target).toHaveFocus()
    expect(target).toHaveAttribute('tabindex', '-1')
  })

  it('keeps the toast live region outside the inert page, so a toast shown as it closes is announced', () => {
    function ConfirmAndToast() {
      const [open, setOpen] = useState(true)
      const toast = useToast()
      return open ? (
        <Dialog title="Close this incident?" onClose={() => setOpen(false)}>
          <button
            type="button"
            onClick={() => {
              toast.show({ message: 'Incident closed' })
              setOpen(false)
            }}
          >
            Close incident
          </button>
        </Dialog>
      ) : null
    }
    const { container } = render(
      <MemoryRouter>
        <ToastProvider>
          <ConfirmAndToast />
        </ToastProvider>
      </MemoryRouter>,
    )
    expect(container).toHaveAttribute('inert')
    expect(screen.getByRole('status').closest('[inert]')).toBeNull()

    act(() => screen.getByRole('button', { name: 'Close incident' }).click())

    const region = screen.getByRole('status')
    expect(region).toHaveTextContent('Incident closed')
    expect(region.closest('[inert]')).toBeNull()
  })
})
