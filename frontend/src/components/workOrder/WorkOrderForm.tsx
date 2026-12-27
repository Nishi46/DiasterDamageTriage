import type { ReactNode } from 'react'
import {
  COUNTER_ANNOUNCE_WITHIN,
  LIMITS,
  SERVER_FIELD,
  dirtyFields,
  type FormField,
  type FormState,
  type FormValues,
  type TextField,
} from '../../lib/workOrderForm'
import type { CrewOption, DescriptionSource } from '../../types/workOrder'
import { ListEditor } from './ListEditor'
import { EditedChip, SourceBadge } from './SourceBadge'
import styles from './WorkOrderForm.module.css'

// One form per page, so fixed ids.
const FIELD_ID: Record<FormField, string> = {
  title: 'work-order-title',
  description: 'work-order-description',
  locationNote: 'work-order-location-note',
  crewType: 'work-order-crew',
  equipment: 'work-order-equipment',
  safetyNotes: 'work-order-safety-notes',
  dispatcherNotes: 'work-order-dispatcher-notes',
}

const TEXT_LIMIT: Record<TextField, number> = {
  title: LIMITS.title,
  description: LIMITS.description,
  locationNote: LIMITS.locationNote,
  dispatcherNotes: LIMITS.dispatcherNotes,
}

export interface WorkOrderFormProps {
  state: FormState
  errors: Partial<Record<FormField, string>>
  // The server's `edited_fields` (snake_case names).
  editedFields: readonly string[]
  crewOptions: readonly CrewOption[]
  descriptionSource: DescriptionSource
  onChange: <F extends FormField>(field: F, value: FormValues[F]) => void
}

// The editable order (design: Form fields). Every field has a visible label, a counter where it has a limit, an
// inline error with aria-invalid, an "Edited" chip for fields the server says were edited, and "Not saved yet" with a
// rule for fields changed since the last save. D14 cut the "Kept your version" markers.
export function WorkOrderForm({ state, errors, editedFields, crewOptions, descriptionSource, onChange }: WorkOrderFormProps) {
  const dirty = new Set(dirtyFields(state))
  const values = state.current
  const edited = (field: FormField) => editedFields.includes(SERVER_FIELD[field])

  const describedBy = (field: FormField, extra: string[] = []) =>
    [...extra, errors[field] ? `${FIELD_ID[field]}-error` : '', edited(field) ? `${FIELD_ID[field]}-edited` : '']
      .filter(Boolean)
      .join(' ') || undefined

  const field = (name: FormField, label: ReactNode, control: ReactNode, after?: ReactNode, labelExtra?: ReactNode) => (
    <div className={[styles.field, dirty.has(name) ? styles.unsaved : ''].join(' ')} data-unsaved={dirty.has(name) || undefined}>
      <div className={styles.labelRow}>
        {label}
        {labelExtra}
        {edited(name) && <EditedChip descriptionId={`${FIELD_ID[name]}-edited`} />}
      </div>
      {control}
      {errors[name] && (
        <p id={`${FIELD_ID[name]}-error`} className={styles.error}>
          {errors[name]}
        </p>
      )}
      {after}
      {dirty.has(name) && <p className={styles.unsavedText}>Not saved yet</p>}
    </div>
  )

  const counter = (name: TextField) => {
    const limit = TEXT_LIMIT[name]
    const length = values[name].length
    return (
      <p
        id={`${FIELD_ID[name]}-count`}
        className={[styles.counter, length > limit ? styles.over : ''].join(' ')}
        aria-live={limit - length <= COUNTER_ANNOUNCE_WITHIN ? 'polite' : 'off'}
      >
        {length} / {limit}
      </p>
    )
  }

  const textLabel = (name: FormField, text: string) => (
    <label htmlFor={FIELD_ID[name]} className={styles.label}>
      {text}
    </label>
  )

  const input = (name: 'title' | 'locationNote') => (
    <input
      id={FIELD_ID[name]}
      className={styles.input}
      type="text"
      value={values[name]}
      aria-invalid={errors[name] ? true : undefined}
      aria-describedby={describedBy(name, [`${FIELD_ID[name]}-count`])}
      onChange={(event) => onChange(name, event.target.value)}
    />
  )

  const textarea = (name: 'description' | 'dispatcherNotes', rows: number) => (
    <textarea
      id={FIELD_ID[name]}
      className={styles.textarea}
      rows={rows}
      value={values[name]}
      aria-invalid={errors[name] ? true : undefined}
      aria-describedby={describedBy(name, [`${FIELD_ID[name]}-count`])}
      onChange={(event) => onChange(name, event.target.value)}
    />
  )

  const list = (name: 'equipment' | 'safetyNotes', label: string, addLabel: string, emptyText: string) =>
    field(
      name,
      <span id={`${FIELD_ID[name]}-label`} className={styles.label}>
        {label}
      </span>,
      <ListEditor
        label={label}
        labelledBy={`${FIELD_ID[name]}-label`}
        addLabel={addLabel}
        emptyText={emptyText}
        items={values[name]}
        onChange={(items) => onChange(name, items)}
      />,
    )

  return (
    <div className={styles.form}>
      {field('title', textLabel('title', 'Title'), input('title'), counter('title'))}
      {field(
        'description',
        textLabel('description', 'Description'),
        textarea('description', 6),
        counter('description'),
        <SourceBadge source={descriptionSource} edited={edited('description') || dirty.has('description')} />,
      )}
      {field('locationNote', textLabel('locationNote', 'Location note'), input('locationNote'), counter('locationNote'))}
      {field(
        'crewType',
        textLabel('crewType', 'Crew'),
        <select
          id={FIELD_ID.crewType}
          className={styles.select}
          value={values.crewType}
          aria-describedby={describedBy('crewType')}
          onChange={(event) => onChange('crewType', event.target.value)}
        >
          {/* A crew the rules file no longer lists still shows, rather than silently becoming the first option. */}
          {!crewOptions.some((option) => option.value === values.crewType) && (
            <option value={values.crewType}>{values.crewType}</option>
          )}
          {crewOptions.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>,
      )}
      {list('equipment', 'Equipment', 'Add equipment', 'No equipment listed.')}
      {list('safetyNotes', 'Safety notes', 'Add safety note', 'No safety notes listed.')}
      {field(
        'dispatcherNotes',
        textLabel('dispatcherNotes', 'Notes for the crew (optional)'),
        textarea('dispatcherNotes', 3),
        counter('dispatcherNotes'),
      )}
    </div>
  )
}
