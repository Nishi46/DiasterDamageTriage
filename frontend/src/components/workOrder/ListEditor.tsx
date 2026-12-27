import { ArrowDown, ArrowUp } from 'lucide-react'
import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'
import { LIMITS } from '../../lib/workOrderForm'
import { Button } from '../ui/Button'
import styles from './ListEditor.module.css'

export interface ListEditorProps {
  label: string
  addLabel: string
  emptyText: string
  items: string[]
  onChange: (items: string[]) => void
  // The id of the list's label element, when the caller renders the visible label itself.
  labelledBy?: string
}

type Control = 'up' | 'down' | 'remove'
type FocusTarget = { index: number; control: Control } | 'input'

// An ordered list a dispatcher can add to, reorder and trim by keyboard (design: List editor). Every button names its
// item; focus stays on a moved item and goes to the next item (or the input) after Remove.
export function ListEditor({ label, addLabel, emptyText, items, onChange, labelledBy }: ListEditorProps) {
  const baseId = useId()
  const listLabelId = labelledBy ?? `${baseId}-label`
  const inputId = `${baseId}-input`
  const counterId = `${baseId}-counter`
  const errorId = `${baseId}-error`
  const [draft, setDraft] = useState('')
  const buttons = useRef(new Map<string, HTMLButtonElement>())
  const input = useRef<HTMLInputElement>(null)
  const focusNext = useRef<FocusTarget | null>(null)

  useEffect(() => {
    const target = focusNext.current
    if (target === null) return
    focusNext.current = null
    if (target === 'input') input.current?.focus()
    else buttons.current.get(`${target.index}:${target.control}`)?.focus()
  }, [items])

  const trimmed = draft.trim()
  const duplicate = trimmed !== '' && items.some((item) => item.toLowerCase() === trimmed.toLowerCase())
  const tooLong = draft.length > LIMITS.listItem
  const full = items.length >= LIMITS.listItems
  const error = duplicate ? 'Already in the list.' : tooLong ? `Keep each item to ${LIMITS.listItem} characters.` : null
  const canAdd = trimmed !== '' && error === null

  const add = () => {
    if (!canAdd) return
    focusNext.current = 'input'
    onChange([...items, trimmed])
    setDraft('')
  }

  const move = (index: number, by: -1 | 1) => {
    const to = index + by
    if (to < 0 || to >= items.length) return
    const next = [...items]
    ;[next[index], next[to]] = [next[to], next[index]]
    focusNext.current = { index: to, control: by < 0 ? 'up' : 'down' }
    onChange(next)
  }

  const remove = (index: number) => {
    const next = items.filter((_, i) => i !== index)
    focusNext.current = next.length === 0 ? 'input' : { index: Math.min(index, next.length - 1), control: 'remove' }
    onChange(next)
  }

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key !== 'Enter') return
    event.preventDefault()
    add()
  }

  const register = (index: number, control: Control) => (element: HTMLButtonElement | null) => {
    const key = `${index}:${control}`
    if (element) buttons.current.set(key, element)
    else buttons.current.delete(key)
  }

  return (
    <div className={styles.editor}>
      {!labelledBy && (
        <span id={listLabelId} className="visually-hidden">
          {label}
        </span>
      )}
      {items.length === 0 ? (
        <p className={styles.empty}>{emptyText}</p>
      ) : (
        <ol className={styles.list} aria-labelledby={listLabelId}>
          {items.map((item, index) => (
            <li key={item} className={styles.item}>
              <span className={styles.number} aria-hidden="true">
                {index + 1}
              </span>
              <span className={styles.text} data-item-text>
                {item}
              </span>
              <span className={styles.buttons}>
                <Button
                  ref={register(index, 'up')}
                  variant="secondary"
                  icon={ArrowUp}
                  aria-label={`Move '${item}' up`}
                  ariaDisabled={index === 0}
                  onClick={() => move(index, -1)}
                />
                <Button
                  ref={register(index, 'down')}
                  variant="secondary"
                  icon={ArrowDown}
                  aria-label={`Move '${item}' down`}
                  ariaDisabled={index === items.length - 1}
                  onClick={() => move(index, 1)}
                />
                <Button
                  ref={register(index, 'remove')}
                  variant="secondary"
                  aria-label={`Remove '${item}'`}
                  onClick={() => remove(index)}
                >
                  Remove
                </Button>
              </span>
            </li>
          ))}
        </ol>
      )}
      {full ? (
        <p className={styles.full}>
          {LIMITS.listItems} items is the most a list can hold. Remove one to add another.
        </p>
      ) : (
        <div className={styles.add}>
          <label htmlFor={inputId} className={styles.addLabel}>
            {addLabel}
          </label>
          <div className={styles.addRow}>
            <input
              ref={input}
              id={inputId}
              className={styles.input}
              type="text"
              value={draft}
              aria-invalid={error ? true : undefined}
              aria-describedby={[counterId, error ? errorId : ''].filter(Boolean).join(' ')}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={onKeyDown}
            />
            <Button variant="secondary" ariaDisabled={!canAdd} onClick={add}>
              Add
            </Button>
          </div>
          <div className={styles.meta}>
            {error && (
              <p id={errorId} className={styles.error}>
                {error}
              </p>
            )}
            <p id={counterId} className={[styles.counter, tooLong ? styles.over : ''].join(' ')}>
              {draft.length} / {LIMITS.listItem}
            </p>
          </div>
        </div>
      )}
    </div>
  )
}
