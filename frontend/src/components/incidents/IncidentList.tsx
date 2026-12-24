import { useEffect, useId, useRef, useState, type KeyboardEvent, type Ref } from 'react'
import type { IncidentListItem } from '../../types/incident'
import { IncidentRow } from './IncidentRow'
import styles from './IncidentList.module.css'

// Where the current selection came from: the list keeps focus for its own, and only scrolls for the map's.
export type SelectionOrigin = 'list' | 'map'

export interface IncidentListProps {
  items: IncidentListItem[]
  selectedId: string | null
  selectionOrigin: SelectionOrigin | null
  onSelect: (id: string) => void
  now?: number
  // Updated tags by incident id, already in words.
  tags?: ReadonlyMap<string, string>
  ref?: Ref<HTMLDivElement>
}

interface Cursor {
  id: string | null
  // The selection when the cursor last moved. A newer selection (from the map) moves the cursor to it.
  selectionAtMove: string | null
}

function scrollRowIntoView(element: Element | null) {
  element?.scrollIntoView?.({ block: 'nearest' })
}

// A single-select listbox: arrows and j/k move the cursor, Space selects (design, Screen D). The design's
// "Enter opens the incident" needs the incident page from Feature 7 (task 58); until then Enter selects too.
export function IncidentList({ items, selectedId, selectionOrigin, onSelect, now, tags, ref }: IncidentListProps) {
  const baseId = useId()
  const listRef = useRef<HTMLDivElement | null>(null)
  const [cursor, setCursor] = useState<Cursor>({ id: null, selectionAtMove: null })
  const [focused, setFocused] = useState(false)

  const optionId = (id: string) => `${baseId}-incident-${id}`
  const has = (id: string | null): id is string => id !== null && items.some((item) => item.id === id)

  let activeId: string | null
  if (cursor.selectionAtMove !== selectedId && has(selectedId)) activeId = selectedId
  else if (has(cursor.id)) activeId = cursor.id
  else if (has(selectedId)) activeId = selectedId
  else activeId = items[0]?.id ?? null

  const moveTo = (id: string | null) => setCursor({ id, selectionAtMove: selectedId })

  useEffect(() => {
    if (selectionOrigin !== 'map' || selectedId === null) return
    scrollRowIntoView(document.getElementById(optionId(selectedId)))
    // optionId only depends on baseId, which never changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId, selectionOrigin])

  useEffect(() => {
    if (focused && activeId !== null) scrollRowIntoView(document.getElementById(optionId(activeId)))
    // optionId only depends on baseId, which never changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focused, activeId])

  const select = (id: string) => {
    setCursor({ id, selectionAtMove: id })
    onSelect(id)
  }

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (items.length === 0 || activeId === null) return
    const index = items.findIndex((item) => item.id === activeId)
    const last = items.length - 1
    switch (event.key) {
      case 'ArrowDown':
      case 'j':
        moveTo(items[Math.min(index + 1, last)].id)
        break
      case 'ArrowUp':
      case 'k':
        moveTo(items[Math.max(index - 1, 0)].id)
        break
      case 'Home':
        moveTo(items[0].id)
        break
      case 'End':
        moveTo(items[last].id)
        break
      case ' ':
      case 'Enter':
        select(activeId)
        break
      default:
        return
    }
    event.preventDefault()
  }

  const setRefs = (element: HTMLDivElement | null) => {
    listRef.current = element
    if (typeof ref === 'function') ref(element)
    else if (ref) ref.current = element
  }

  return (
    <div
      ref={setRefs}
      role="listbox"
      aria-label="Incidents"
      tabIndex={0}
      aria-activedescendant={activeId !== null ? optionId(activeId) : undefined}
      className={styles.listbox}
      onKeyDown={handleKeyDown}
      onFocus={() => setFocused(true)}
      onBlur={() => setFocused(false)}
    >
      {items.map((item) => (
        <IncidentRow
          key={item.id}
          item={item}
          optionId={optionId(item.id)}
          selected={item.id === selectedId}
          active={focused && item.id === activeId}
          now={now}
          tag={tags?.get(item.id)}
          onClick={() => {
            select(item.id)
            listRef.current?.focus({ preventScroll: true })
          }}
        />
      ))}
    </div>
  )
}
