import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { HeldPill } from '../components/incidents/HeldPill'
import { IncidentList } from '../components/incidents/IncidentList'
import { LIST_HOLD_IDLE_MS } from '../lib/listHold'
import { priorityBand } from '../lib/priority'
import { makeIncident } from '../test/incidentFixtures'
import type { IncidentListItem } from '../types/incident'
import { TAG_VISIBLE_MS, useHeldList } from './useHeldList'

const ROW_HEIGHT = 76

function row(id: string, priority: number | null = 50, version = 1): IncidentListItem {
  return makeIncident({ id, summary: `Summary ${id}`, priority, priorityBand: priorityBand(priority), version })
}

function Harness({
  items,
  selectedId = null,
  resetKey,
}: {
  items: IncidentListItem[]
  selectedId?: string | null
  resetKey?: string
}) {
  const { items: shown, tags, pill, quietLine, apply, listRef } = useHeldList(items, { selectedId, resetKey })
  return (
    <div data-testid="scroller" style={{ overflowY: 'auto' }}>
      <HeldPill pill={pill} onShow={apply} />
      {quietLine && <p>{quietLine}</p>}
      <IncidentList
        ref={listRef}
        items={shown}
        tags={tags}
        selectedId={selectedId}
        selectionOrigin={null}
        onSelect={() => {}}
      />
    </div>
  )
}

function shownIds(): string[] {
  return within(screen.getByRole('listbox'))
    .getAllByRole('option')
    .map((option) => option.getAttribute('data-incident-id') ?? '')
}

function optionFor(id: string): HTMLElement {
  const option = screen.getByRole('listbox').querySelector(`[data-incident-id="${id}"]`)
  if (!(option instanceof HTMLElement)) throw new Error(`no row ${id}`)
  return option
}

const advance = (ms: number) => act(() => vi.advanceTimersByTime(ms))

const BEFORE = [row('a', 80), row('b', 55), row('c', 30)]

beforeEach(() => {
  vi.useFakeTimers()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('useHeldList', () => {
  it('an unheld list shows a refresh at once and tags a new row for 5 s', () => {
    const { rerender } = render(<Harness items={BEFORE} />)

    rerender(<Harness items={[row('n', 20), ...BEFORE]} />)

    expect(shownIds()).toEqual(['n', 'a', 'b', 'c'])
    expect(optionFor('n')).toHaveTextContent('Updated: new')
    expect(screen.queryByRole('button', { name: /show/ })).not.toBeInTheDocument()

    advance(TAG_VISIBLE_MS)
    expect(optionFor('n')).not.toHaveTextContent('Updated')
  })

  it('the first load tags nothing', () => {
    const { rerender } = render(<Harness items={[]} />)
    rerender(<Harness items={BEFORE} />)

    expect(screen.queryByText(/Updated/)).not.toBeInTheDocument()
  })

  it('focus in the list holds: rows freeze, changed rows are tagged, the pill waits; blur applies', () => {
    const { rerender } = render(<Harness items={BEFORE} />)
    act(() => screen.getByRole('listbox').focus())

    // b jumps from 55 Medium to 82 High, and a new High arrives.
    const after = [row('h', 90), row('b', 82, 2), row('a', 80), row('c', 30)]
    rerender(<Harness items={after} />)

    expect(shownIds()).toEqual(['a', 'b', 'c'])
    expect(optionFor('b')).toHaveTextContent('55') // the frozen badge
    expect(optionFor('b')).toHaveTextContent('Updated: now 82 High (was 55 Medium)')
    expect(screen.getByRole('button', { name: '2 updates · 1 new High — show' })).toBeInTheDocument()

    // Tags on frozen rows stay until applied, past the usual 5 s.
    advance(TAG_VISIBLE_MS * 3)
    expect(optionFor('b')).toHaveTextContent('Updated: now 82 High')

    act(() => screen.getByRole('listbox').blur())

    expect(shownIds()).toEqual(['h', 'b', 'a', 'c'])
    expect(screen.queryByRole('button', { name: /show/ })).not.toBeInTheDocument()
    expect(optionFor('h')).toHaveTextContent('Updated: new')
  })

  it('a pointer move holds for 10 s, then the updates apply on their own', () => {
    const { rerender } = render(<Harness items={BEFORE} />)
    fireEvent.pointerMove(optionFor('b'))
    rerender(<Harness items={[row('n', 20), ...BEFORE]} />)

    advance(LIST_HOLD_IDLE_MS - 1)
    expect(shownIds()).toEqual(['a', 'b', 'c'])
    expect(screen.getByRole('button', { name: '1 update — show' })).toBeInTheDocument()

    advance(1)
    expect(shownIds()).toEqual(['n', 'a', 'b', 'c'])
  })

  it('another pointer move restarts the 10 s', () => {
    const { rerender } = render(<Harness items={BEFORE} />)
    fireEvent.pointerMove(optionFor('a'))
    rerender(<Harness items={[row('n', 20), ...BEFORE]} />)

    advance(LIST_HOLD_IDLE_MS - 1_000)
    fireEvent.pointerMove(optionFor('b'))
    advance(LIST_HOLD_IDLE_MS - 1)
    expect(shownIds()).toEqual(['a', 'b', 'c'])

    advance(1)
    expect(shownIds()).toEqual(['n', 'a', 'b', 'c'])
  })

  it('a touch holds for 10 s', () => {
    const { rerender } = render(<Harness items={BEFORE} />)
    fireEvent.touchStart(optionFor('a'))
    rerender(<Harness items={[row('n', 20), ...BEFORE]} />)

    advance(LIST_HOLD_IDLE_MS - 1)
    expect(shownIds()).toEqual(['a', 'b', 'c'])
    advance(1)
    expect(shownIds()).toEqual(['n', 'a', 'b', 'c'])
  })

  it('the pill applies everything while the hold goes on, and the selected row stays selected', () => {
    const { rerender } = render(<Harness items={BEFORE} selectedId="b" />)
    act(() => screen.getByRole('listbox').focus())
    rerender(<Harness items={[row('n', 20), ...BEFORE]} selectedId="b" />)

    fireEvent.click(screen.getByRole('button', { name: '1 update — show' }))

    expect(shownIds()).toEqual(['n', 'a', 'b', 'c'])
    expect(optionFor('b')).toHaveAttribute('aria-selected', 'true')
    expect(screen.queryByRole('button', { name: /show/ })).not.toBeInTheDocument()

    // Still held: the next refresh waits again.
    rerender(<Harness items={[row('m', 10), row('n', 20), ...BEFORE]} selectedId="b" />)
    expect(shownIds()).toEqual(['n', 'a', 'b', 'c'])
  })

  it("applying keeps the selected row's place in the viewport (3 rows inserted above it)", () => {
    // Rows lay out top to bottom at the row height, in DOM order.
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
      const index = Array.from(this.parentElement?.children ?? []).indexOf(this)
      return { top: index * ROW_HEIGHT, bottom: (index + 1) * ROW_HEIGHT } as DOMRect
    })
    const { rerender } = render(<Harness items={BEFORE} selectedId="c" />)
    const scroller = screen.getByTestId('scroller')
    scroller.scrollTop = 100
    act(() => screen.getByRole('listbox').focus())

    rerender(<Harness items={[row('x', 95), row('y', 94), row('z', 93), ...BEFORE]} selectedId="c" />)
    fireEvent.click(screen.getByRole('button', { name: /show/ }))

    expect(shownIds()).toEqual(['x', 'y', 'z', 'a', 'b', 'c'])
    expect(scroller.scrollTop).toBe(100 + 3 * ROW_HEIGHT)
  })

  it('anchors on the row under the pointer when nothing is selected (rows removed above it)', () => {
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
      const index = Array.from(this.parentElement?.children ?? []).indexOf(this)
      return { top: index * ROW_HEIGHT, bottom: (index + 1) * ROW_HEIGHT } as DOMRect
    })
    const { rerender } = render(<Harness items={BEFORE} />)
    const scroller = screen.getByTestId('scroller')
    scroller.scrollTop = 200
    fireEvent.pointerMove(optionFor('c'))

    rerender(<Harness items={[row('c', 30)]} />)
    advance(LIST_HOLD_IDLE_MS)

    expect(shownIds()).toEqual(['c'])
    expect(scroller.scrollTop).toBe(200 - 2 * ROW_HEIGHT)
  })

  it('more than 5 changes while held: the pill counts them and rows get no tags', () => {
    const { rerender } = render(<Harness items={BEFORE} />)
    act(() => screen.getByRole('listbox').focus())
    const added = ['n1', 'n2', 'n3', 'n4', 'n5', 'n6'].map((id) => row(id, 20))

    rerender(<Harness items={[...BEFORE, ...added]} />)

    expect(screen.getByRole('button', { name: '6 incidents updated — show' })).toBeInTheDocument()
    expect(screen.queryByText(/Updated:/)).not.toBeInTheDocument()
  })

  it('more than 5 changes on an unheld list show the quiet line for 5 s instead of tags', () => {
    const { rerender } = render(<Harness items={BEFORE} />)
    const added = ['n1', 'n2', 'n3', 'n4', 'n5', 'n6'].map((id) => row(id, 20))

    rerender(<Harness items={[...BEFORE, ...added]} />)

    expect(screen.getByText('6 incidents updated')).toBeInTheDocument()
    expect(screen.queryByText(/Updated:/)).not.toBeInTheDocument()
    advance(TAG_VISIBLE_MS)
    expect(screen.queryByText('6 incidents updated')).not.toBeInTheDocument()
  })

  it('a version change with no visible move still counts as an update in the pill', () => {
    const { rerender } = render(<Harness items={BEFORE} />)
    act(() => screen.getByRole('listbox').focus())

    rerender(<Harness items={[row('a', 82, 2), BEFORE[1], BEFORE[2]]} />)

    expect(screen.getByRole('button', { name: '1 update — show' })).toBeInTheDocument()
  })

  it('a refetch with nothing new shows no pill', () => {
    const { rerender } = render(<Harness items={BEFORE} />)
    act(() => screen.getByRole('listbox').focus())

    rerender(<Harness items={BEFORE.map((item) => ({ ...item }))} />)

    expect(screen.queryByRole('button', { name: /show/ })).not.toBeInTheDocument()
  })

  it('a new resetKey (Show more, a new filter) shows the latest rows at once, even while held', () => {
    const { rerender } = render(<Harness items={BEFORE} resetKey="1" />)
    act(() => screen.getByRole('listbox').focus())

    rerender(<Harness items={[...BEFORE, row('p2', 10)]} resetKey="2" />)

    expect(shownIds()).toEqual(['a', 'b', 'c', 'p2'])
    expect(screen.queryByText(/Updated/)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /show/ })).not.toBeInTheDocument()
  })
})

describe('HeldPill', () => {
  it('announces once when it appears, and again only when a new High arrives', () => {
    const { rerender } = render(<HeldPill pill={null} onShow={() => {}} />)
    const status = screen.getByRole('status')
    expect(status).toHaveTextContent('')

    rerender(<HeldPill pill={{ text: '2 updates — show', newHigh: 0 }} onShow={() => {}} />)
    expect(status).toHaveTextContent('2 updates. Select show to apply them.')

    rerender(<HeldPill pill={{ text: '3 updates — show', newHigh: 0 }} onShow={() => {}} />)
    expect(status).toHaveTextContent('2 updates. Select show to apply them.')

    rerender(<HeldPill pill={{ text: '4 updates · 1 new High — show', newHigh: 1 }} onShow={() => {}} />)
    expect(status).toHaveTextContent('4 updates · 1 new High. Select show to apply them.')

    rerender(<HeldPill pill={null} onShow={() => {}} />)
    expect(status).toHaveTextContent('')
  })

  it('is a button that applies the updates', () => {
    const onShow = vi.fn()
    render(<HeldPill pill={{ text: '1 update — show', newHigh: 0 }} onShow={onShow} />)

    fireEvent.click(screen.getByRole('button', { name: '1 update — show' }))

    expect(onShow).toHaveBeenCalledTimes(1)
  })
})
