import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { LIMITS } from '../../lib/workOrderForm'
import { ListEditor } from './ListEditor'

function Harness({ initial, onChange }: { initial: string[]; onChange?: (items: string[]) => void }) {
  const [items, setItems] = useState(initial)
  return (
    <ListEditor
      label="Equipment"
      addLabel="Add equipment"
      emptyText="No equipment listed."
      items={items}
      onChange={(next) => {
        setItems(next)
        onChange?.(next)
      }}
    />
  )
}

const ITEMS = ['Chainsaw', 'Chipper', 'Cones']

function itemTexts() {
  return screen.getAllByRole('listitem').map((li) => li.querySelector('[data-item-text]')?.textContent)
}

describe('ListEditor', () => {
  it('lists the items in order, with named buttons', () => {
    render(<Harness initial={ITEMS} />)
    expect(screen.getByRole('list', { name: 'Equipment' })).toBeInTheDocument()
    expect(itemTexts()).toEqual(ITEMS)
    expect(screen.getByRole('button', { name: "Move 'Chipper' up" })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: "Move 'Chipper' down" })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: "Remove 'Chipper'" })).toBeInTheDocument()
  })

  it("disables the top item's up and the bottom item's down, but keeps them focusable", () => {
    render(<Harness initial={ITEMS} />)
    expect(screen.getByRole('button', { name: "Move 'Chainsaw' up" })).toHaveAttribute('aria-disabled', 'true')
    expect(screen.getByRole('button', { name: "Move 'Cones' down" })).toHaveAttribute('aria-disabled', 'true')
    expect(screen.getByRole('button', { name: "Move 'Chipper' up" })).not.toHaveAttribute('aria-disabled')
  })

  it('moves an item by keyboard and keeps focus on it', async () => {
    const user = userEvent.setup()
    render(<Harness initial={ITEMS} />)
    screen.getByRole('button', { name: "Move 'Chipper' up" }).focus()
    await user.keyboard('{Enter}')

    expect(itemTexts()).toEqual(['Chipper', 'Chainsaw', 'Cones'])
    expect(screen.getByRole('button', { name: "Move 'Chipper' up" })).toHaveFocus()

    screen.getByRole('button', { name: "Move 'Chipper' down" }).focus()
    await user.keyboard('{Enter}')
    expect(itemTexts()).toEqual(ITEMS)
    expect(screen.getByRole('button', { name: "Move 'Chipper' down" })).toHaveFocus()
  })

  it('a disabled move does nothing', async () => {
    const user = userEvent.setup()
    const onChange = vi.fn()
    render(<Harness initial={ITEMS} onChange={onChange} />)
    await user.click(screen.getByRole('button', { name: "Move 'Chainsaw' up" }))
    expect(onChange).not.toHaveBeenCalled()
  })

  it('removes an item and moves focus to the next one', async () => {
    const user = userEvent.setup()
    render(<Harness initial={ITEMS} />)
    screen.getByRole('button', { name: "Remove 'Chipper'" }).focus()
    await user.keyboard('{Enter}')

    expect(itemTexts()).toEqual(['Chainsaw', 'Cones'])
    expect(screen.getByRole('button', { name: "Remove 'Cones'" })).toHaveFocus()
  })

  it('removing the last item moves focus to the add input', async () => {
    const user = userEvent.setup()
    render(<Harness initial={['Cones']} />)
    await user.click(screen.getByRole('button', { name: "Remove 'Cones'" }))

    expect(screen.getByText('No equipment listed.')).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'Add equipment' })).toHaveFocus()
  })

  it('adds with Enter, then clears the input', async () => {
    const user = userEvent.setup()
    render(<Harness initial={ITEMS} />)
    const input = screen.getByRole('textbox', { name: 'Add equipment' })
    await user.type(input, '  Detour signs {Enter}')

    expect(itemTexts()).toEqual([...ITEMS, 'Detour signs'])
    expect(input).toHaveValue('')
    expect(input).toHaveFocus()
  })

  it('adds with the button', async () => {
    const user = userEvent.setup()
    render(<Harness initial={[]} />)
    await user.type(screen.getByRole('textbox', { name: 'Add equipment' }), 'Rope')
    await user.click(screen.getByRole('button', { name: 'Add' }))
    expect(itemTexts()).toEqual(['Rope'])
  })

  it('Add is disabled while the input is empty', async () => {
    const user = userEvent.setup()
    const onChange = vi.fn()
    render(<Harness initial={ITEMS} onChange={onChange} />)
    const add = screen.getByRole('button', { name: 'Add' })
    expect(add).toHaveAttribute('aria-disabled', 'true')
    await user.click(add)
    await user.type(screen.getByRole('textbox', { name: 'Add equipment' }), '   {Enter}')
    expect(onChange).not.toHaveBeenCalled()
  })

  it('refuses a duplicate', async () => {
    const user = userEvent.setup()
    const onChange = vi.fn()
    render(<Harness initial={ITEMS} onChange={onChange} />)
    const input = screen.getByRole('textbox', { name: 'Add equipment' })
    await user.type(input, 'chipper{Enter}')

    expect(screen.getByText('Already in the list.')).toBeInTheDocument()
    expect(input).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByRole('button', { name: 'Add' })).toHaveAttribute('aria-disabled', 'true')
    expect(onChange).not.toHaveBeenCalled()
  })

  it('refuses an item over the length limit, with the counter', async () => {
    const onChange = vi.fn()
    render(<Harness initial={ITEMS} onChange={onChange} />)
    const input = screen.getByRole('textbox', { name: 'Add equipment' })
    const user = userEvent.setup()
    await user.click(input)
    await user.paste('x'.repeat(LIMITS.listItem + 1))

    expect(screen.getByText(`${LIMITS.listItem + 1} / ${LIMITS.listItem}`)).toBeInTheDocument()
    expect(screen.getByText('Keep each item to 120 characters.')).toBeInTheDocument()
    await user.keyboard('{Enter}')
    expect(onChange).not.toHaveBeenCalled()
  })

  it('replaces the input with a note at 20 items', () => {
    const full = Array.from({ length: LIMITS.listItems }, (_, i) => `Item ${i + 1}`)
    render(<Harness initial={full} />)
    expect(screen.queryByRole('textbox', { name: 'Add equipment' })).not.toBeInTheDocument()
    expect(screen.getByText('20 items is the most a list can hold. Remove one to add another.')).toBeInTheDocument()
  })

  it('shows the empty text for an empty list', () => {
    render(<Harness initial={[]} />)
    expect(screen.getByText('No equipment listed.')).toBeInTheDocument()
    expect(screen.queryByRole('listitem')).not.toBeInTheDocument()
  })

  it('Enter in the input does not submit a surrounding form', async () => {
    const onSubmit = vi.fn((event: Event) => event.preventDefault())
    render(
      <form onSubmit={(event) => onSubmit(event.nativeEvent)}>
        <Harness initial={[]} />
      </form>,
    )
    const user = userEvent.setup()
    await user.type(screen.getByRole('textbox', { name: 'Add equipment' }), 'Rope{Enter}')
    await act(async () => {})
    expect(onSubmit).not.toHaveBeenCalled()
  })
})
