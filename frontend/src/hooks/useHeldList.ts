import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { describeTag, diffForTags, type ListDiff, type ListTag } from '../lib/listChanges'
import { LIST_HOLD_IDLE_MS, computeAnchoredScrollTop, pickAnchor, shouldHoldList, type ListHoldInputs } from '../lib/listHold'
import type { IncidentListItem } from '../types/incident'

// How long an Updated tag (or the quiet "N incidents updated" line) stays on a list that isn't held.
export const TAG_VISIBLE_MS = 5_000

export interface HeldListOptions {
  selectedId: string | null
  // Changes when the dispatcher asked for a different list (Show more, a new filter). The latest rows then show at
  // once, untagged, even while held: they're the answer to the dispatcher's own action, not updates.
  resetKey?: string
  idleMs?: number
}

export interface HeldPillContent {
  text: string
  newHigh: number
}

export interface HeldList {
  // The rows to render: the frozen snapshot while held, else the latest.
  items: IncidentListItem[]
  // Updated tags in words, by incident id.
  tags: ReadonlyMap<string, string>
  held: boolean
  pill: HeldPillContent | null
  quietLine: string | null
  // Shows the latest rows now (the pill), keeping the anchor row in place.
  apply: () => void
  // Attach to the listbox element: focus, pointer moves and touches on it hold the list.
  listRef: (element: HTMLElement | null) => void
}

interface Recent {
  diff: ListDiff
}

interface PendingAnchor {
  id: string
  top: number
  scroller: Element
  scrollTop: number
}

const NO_TAGS: ReadonlyMap<string, string> = new Map()

function scrollParent(element: HTMLElement): Element {
  for (let parent = element.parentElement; parent; parent = parent.parentElement) {
    const { overflowY } = getComputedStyle(parent)
    if (overflowY === 'auto' || overflowY === 'scroll') return parent
  }
  return document.scrollingElement ?? document.documentElement
}

function rowElement(list: HTMLElement, id: string): Element | null {
  return list.querySelector(`[data-incident-id="${CSS.escape(id)}"]`)
}

// New, removed, or changed (a version or priority change) rows: what the dispatcher hasn't seen yet.
function countPending(shown: IncidentListItem[], latest: IncidentListItem[]): number {
  const before = new Map(shown.map((item) => [item.id, item]))
  let count = 0
  for (const item of latest) {
    const old = before.get(item.id)
    if (!old || old.version !== item.version || old.priority !== item.priority) count += 1
    before.delete(item.id)
  }
  return count + before.size
}

function pillText(pending: number, diff: ListDiff): string {
  if (diff.collapsed !== null) return `${pending} incidents updated — show`
  const updates = pending === 1 ? '1 update' : `${pending} updates`
  const high = diff.newHigh > 0 ? ` · ${diff.newHigh} new High` : ''
  return `${updates}${high} — show`
}

function toWords(tags: ReadonlyMap<string, ListTag>, keep?: ReadonlySet<string>): Map<string, string> {
  const words = new Map<string, string>()
  for (const [id, tag] of tags) if (!keep || keep.has(id)) words.set(id, describeTag(tag))
  return words
}

// Keeps the list still while the dispatcher is using it (design, Screen D "Held updates"): the snapshot stays on
// screen, changed rows get tags in words, and a pill offers the rest. The hold ends when focus leaves the list or
// the pointer (or a touch) has been idle for idleMs; the updates then apply with the anchor row kept in place.
export function useHeldList(items: IncidentListItem[], options: HeldListOptions): HeldList {
  const { selectedId, resetKey, idleMs = LIST_HOLD_IDLE_MS } = options
  const [element, setElement] = useState<HTMLElement | null>(null)
  const [held, setHeld] = useState(false)
  const [snapshot, setSnapshot] = useState(items)
  const [recent, setRecent] = useState<Recent | null>(null)

  const shown = held ? snapshot : items

  // Diff what was on screen against what is now, during render (no effect round trip), to tag the change.
  const [prevShown, setPrevShown] = useState(shown)
  const [prevResetKey, setPrevResetKey] = useState(resetKey)
  if (resetKey !== prevResetKey) {
    setPrevResetKey(resetKey)
    setSnapshot(items)
    setPrevShown(items)
    setRecent(null)
  } else if (prevShown !== shown) {
    setPrevShown(shown)
    if (prevShown.length > 0) {
      const diff = diffForTags(prevShown, shown)
      if (diff.tags.size > 0 || diff.collapsed !== null) setRecent({ diff })
    }
  }

  const heldRef = useRef(false)
  const inputs = useRef<ListHoldInputs>({ focusInList: false, lastPointerMoveAt: null, lastTouchAt: null })
  const hoveredId = useRef<string | null>(null)
  const pendingAnchor = useRef<PendingAnchor | null>(null)
  const latest = useRef({ items, selectedId, shown })

  useLayoutEffect(() => {
    latest.current = { items, selectedId, shown }
  })

  // Remembers where the anchor row is before the rows change; the layout effect below restores it.
  const captureAnchor = useCallback(() => {
    if (!element) return
    const { selectedId: selected, shown: rows } = latest.current
    const onScreen = (id: string | null) => (id !== null && rows.some((item) => item.id === id) ? id : null)
    const id = pickAnchor(onScreen(selected), onScreen(hoveredId.current))
    const row = id === null ? null : rowElement(element, id)
    if (id === null || !row) return
    const scroller = scrollParent(element)
    pendingAnchor.current = { id, top: row.getBoundingClientRect().top, scroller, scrollTop: scroller.scrollTop }
  }, [element])

  useLayoutEffect(() => {
    const anchor = pendingAnchor.current
    if (!anchor || !element) return
    pendingAnchor.current = null
    const row = rowElement(element, anchor.id)
    if (!row) return
    anchor.scroller.scrollTop = computeAnchoredScrollTop({
      prevRowTop: anchor.top,
      prevScrollTop: anchor.scrollTop,
      nextRowTop: row.getBoundingClientRect().top,
    })
  }, [shown, element])

  const apply = useCallback(() => {
    captureAnchor()
    setSnapshot(latest.current.items)
  }, [captureAnchor])

  useEffect(() => {
    if (!element) return
    let timer: ReturnType<typeof setTimeout> | null = null

    const evaluate = () => {
      const now = Date.now()
      const hold = shouldHoldList(inputs.current, now, idleMs)
      if (hold && !heldRef.current) {
        heldRef.current = true
        setSnapshot(latest.current.items)
        setHeld(true)
      } else if (!hold && heldRef.current) {
        captureAnchor()
        heldRef.current = false
        setHeld(false)
      }
      if (timer !== null) clearTimeout(timer)
      timer = null
      const { lastPointerMoveAt, lastTouchAt } = inputs.current
      const lastActivity = Math.max(lastPointerMoveAt ?? -Infinity, lastTouchAt ?? -Infinity)
      const remaining = lastActivity + idleMs - now
      if (remaining > 0) timer = setTimeout(evaluate, remaining)
    }

    const rowIdAt = (target: EventTarget | null) =>
      target instanceof Element ? (target.closest('[data-incident-id]')?.getAttribute('data-incident-id') ?? null) : null

    const onFocusIn = () => {
      inputs.current.focusInList = true
      evaluate()
    }
    const onFocusOut = (event: FocusEvent) => {
      if (event.relatedTarget instanceof Node && element.contains(event.relatedTarget)) return
      inputs.current.focusInList = false
      evaluate()
    }
    const onPointerMove = (event: PointerEvent) => {
      if (event.pointerType === 'touch') inputs.current.lastTouchAt = Date.now()
      else inputs.current.lastPointerMoveAt = Date.now()
      hoveredId.current = rowIdAt(event.target)
      evaluate()
    }
    const onPointerLeave = () => {
      hoveredId.current = null
    }
    const onTouch = () => {
      inputs.current.lastTouchAt = Date.now()
      evaluate()
    }

    element.addEventListener('focusin', onFocusIn)
    element.addEventListener('focusout', onFocusOut)
    element.addEventListener('pointermove', onPointerMove)
    element.addEventListener('pointerleave', onPointerLeave)
    element.addEventListener('touchstart', onTouch, { passive: true })
    element.addEventListener('touchmove', onTouch, { passive: true })
    return () => {
      if (timer !== null) clearTimeout(timer)
      element.removeEventListener('focusin', onFocusIn)
      element.removeEventListener('focusout', onFocusOut)
      element.removeEventListener('pointermove', onPointerMove)
      element.removeEventListener('pointerleave', onPointerLeave)
      element.removeEventListener('touchstart', onTouch)
      element.removeEventListener('touchmove', onTouch)
    }
  }, [element, idleMs, captureAnchor])

  // The list element can go away (an empty list) and come back; a held list with no element can't be released.
  useEffect(() => {
    if (element || !heldRef.current) return
    heldRef.current = false
    inputs.current = { focusInList: false, lastPointerMoveAt: null, lastTouchAt: null }
    setHeld(false)
  }, [element])

  useEffect(() => {
    if (!recent) return
    const timer = setTimeout(() => setRecent(null), TAG_VISIBLE_MS)
    return () => clearTimeout(timer)
  }, [recent])

  const heldState = useMemo(() => {
    if (!held || snapshot === items) return null
    const pending = countPending(snapshot, items)
    if (pending === 0) return null
    const diff = diffForTags(snapshot, items)
    // Only rows on screen can carry a tag; new ones wait behind the pill.
    const frozenTags = toWords(diff.tags, new Set(snapshot.map((item) => item.id)))
    return { pill: { text: pillText(pending, diff), newHigh: diff.newHigh }, tags: frozenTags }
  }, [held, snapshot, items])

  const recentTags = useMemo(() => (recent ? toWords(recent.diff.tags) : NO_TAGS), [recent])

  return {
    items: shown,
    tags: heldState?.tags ?? recentTags,
    held,
    pill: heldState?.pill ?? null,
    quietLine: !heldState && recent?.diff.collapsed != null ? `${recent.diff.collapsed} incidents updated` : null,
    apply,
    listRef: setElement,
  }
}
