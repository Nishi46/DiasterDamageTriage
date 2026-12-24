// Held list updates (design, Screen D): while the dispatcher is using the list, rows don't move under them.

// How long after the last pointer move or touch the list stays held (design: LIST_HOLD_IDLE_MS).
export const LIST_HOLD_IDLE_MS = 10_000

export interface ListHoldInputs {
  focusInList: boolean
  lastPointerMoveAt: number | null
  lastTouchAt: number | null
}

function recent(at: number | null, now: number, idleMs: number): boolean {
  return at !== null && now - at < idleMs
}

// Focus in the list, or a pointer move or touch in the last idleMs. A pointer parked without moving doesn't hold,
// and scroll position alone never does.
export function shouldHoldList(inputs: ListHoldInputs, now: number, idleMs: number = LIST_HOLD_IDLE_MS): boolean {
  return (
    inputs.focusInList || recent(inputs.lastPointerMoveAt, now, idleMs) || recent(inputs.lastTouchAt, now, idleMs)
  )
}

export interface AnchorPositions {
  // The anchor row's top before and after the update, in the same coordinates (for example the viewport).
  prevRowTop: number
  prevScrollTop: number
  nextRowTop: number
}

// The scrollTop that keeps the anchor row where it was on screen after rows were inserted or removed above it.
export function computeAnchoredScrollTop({ prevRowTop, prevScrollTop, nextRowTop }: AnchorPositions): number {
  return Math.max(0, prevScrollTop + (nextRowTop - prevRowTop))
}

// The row that must not jump: the selected one, else the one under the pointer.
export function pickAnchor(selectedId: string | null, hoveredId: string | null): string | null {
  return selectedId ?? hoveredId
}
