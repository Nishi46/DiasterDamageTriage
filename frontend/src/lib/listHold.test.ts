import { describe, expect, it } from 'vitest'
import { LIST_HOLD_IDLE_MS, computeAnchoredScrollTop, pickAnchor, shouldHoldList } from './listHold'

const NOW = 1_000_000
const idle = { focusInList: false, lastPointerMoveAt: null, lastTouchAt: null }

describe('shouldHoldList', () => {
  it('uses a 10 s idle time by default', () => {
    expect(LIST_HOLD_IDLE_MS).toBe(10_000)
  })

  it('holds while keyboard focus is in the list, however long ago anything moved', () => {
    expect(shouldHoldList({ ...idle, focusInList: true }, NOW)).toBe(true)
  })

  it('holds 9,999 ms after a pointer move and releases at 10,000', () => {
    expect(shouldHoldList({ ...idle, lastPointerMoveAt: NOW - 9_999 }, NOW)).toBe(true)
    expect(shouldHoldList({ ...idle, lastPointerMoveAt: NOW - 10_000 }, NOW)).toBe(false)
  })

  it('holds 9,999 ms after a touch and releases at 10,000', () => {
    expect(shouldHoldList({ ...idle, lastTouchAt: NOW - 9_999 }, NOW)).toBe(true)
    expect(shouldHoldList({ ...idle, lastTouchAt: NOW - 10_000 }, NOW)).toBe(false)
  })

  it('a pointer parked over the list for 10 s without moving does not hold', () => {
    expect(shouldHoldList({ ...idle, lastPointerMoveAt: NOW - 10_001 }, NOW)).toBe(false)
  })

  it('never holds with no inputs (scroll position alone)', () => {
    expect(shouldHoldList(idle, NOW)).toBe(false)
  })

  it('takes a custom idle time', () => {
    expect(shouldHoldList({ ...idle, lastPointerMoveAt: NOW - 4_000 }, NOW, 5_000)).toBe(true)
    expect(shouldHoldList({ ...idle, lastPointerMoveAt: NOW - 5_000 }, NOW, 5_000)).toBe(false)
  })
})

describe('computeAnchoredScrollTop', () => {
  it('keeps the row at the same viewport offset when 3 rows are inserted above it', () => {
    const rowHeight = 76
    const prevRowTop = 5 * rowHeight
    const nextRowTop = 8 * rowHeight
    const scrollTop = computeAnchoredScrollTop({ prevRowTop, prevScrollTop: 200, nextRowTop })

    expect(scrollTop).toBe(200 + 3 * rowHeight)
    // The row's offset from the top of the viewport is unchanged.
    expect(nextRowTop - scrollTop).toBe(prevRowTop - 200)
  })

  it('scrolls up by the height of rows removed above it', () => {
    expect(computeAnchoredScrollTop({ prevRowTop: 760, prevScrollTop: 400, nextRowTop: 608 })).toBe(248)
  })

  it('never goes below 0', () => {
    expect(computeAnchoredScrollTop({ prevRowTop: 760, prevScrollTop: 50, nextRowTop: 0 })).toBe(0)
  })
})

describe('pickAnchor', () => {
  it('the selected row beats the hovered one', () => {
    expect(pickAnchor('sel', 'hover')).toBe('sel')
  })

  it('falls back to the hovered row, then to none', () => {
    expect(pickAnchor(null, 'hover')).toBe('hover')
    expect(pickAnchor(null, null)).toBeNull()
  })
})
