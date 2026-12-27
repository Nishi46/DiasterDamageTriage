import type {
  CrewOption,
  RefreshChanges,
  StaleReason,
  UpdateWorkOrderRequest,
  WorkOrder,
  WorkOrderFieldChanges,
} from '../types/workOrder'

// The work order form's state and rules (design: Form fields, Decision bar). Pure, so the page and its pieces share
// one definition of "changed", "too long" and "why Approve is blocked".

// The API's limits (spec: update endpoint). The server's 422 is the real check; these keep the dispatcher from
// sending something it will refuse.
export const LIMITS = {
  title: 120,
  description: 2000,
  locationNote: 300,
  dispatcherNotes: 1000,
  listItems: 20,
  listItem: 120,
} as const

// Counters are announced politely only this close to a limit (design: Accessibility).
export const COUNTER_ANNOUNCE_WITHIN = 50

export interface FormValues {
  title: string
  description: string
  locationNote: string
  crewType: string
  equipment: string[]
  safetyNotes: string[]
  dispatcherNotes: string
}

export type FormField = keyof FormValues
export type TextField = 'title' | 'description' | 'locationNote' | 'dispatcherNotes'

export const FORM_FIELDS: readonly FormField[] = [
  'title',
  'description',
  'locationNote',
  'crewType',
  'equipment',
  'safetyNotes',
  'dispatcherNotes',
]

// The server's names, as `edited_fields` holds them.
export const SERVER_FIELD: Record<FormField, string> = {
  title: 'title',
  description: 'description',
  locationNote: 'location_note',
  crewType: 'crew_type',
  equipment: 'equipment',
  safetyNotes: 'safety_notes',
  dispatcherNotes: 'dispatcher_notes',
}

export const FIELD_LABEL: Record<FormField, string> = {
  title: 'Title',
  description: 'Description',
  locationNote: 'Location note',
  crewType: 'Crew',
  equipment: 'Equipment',
  safetyNotes: 'Safety notes',
  dispatcherNotes: 'Notes for the crew',
}

export function valuesFrom(order: WorkOrder): FormValues {
  return {
    title: order.title,
    description: order.description,
    locationNote: order.locationNote ?? '',
    crewType: order.crewType,
    equipment: [...order.equipment],
    safetyNotes: [...order.safetyNotes],
    dispatcherNotes: order.dispatcherNotes ?? '',
  }
}

export interface FormState {
  saved: FormValues
  current: FormValues
}

export type FormAction =
  | { type: 'edit'; field: FormField; value: FormValues[FormField] }
  // New values from the server (a save, a refresh, a refetch): fields the dispatcher hasn't touched take the new
  // value; fields with unsaved edits keep what was typed.
  | { type: 'server'; values: FormValues }
  // Reload after a conflict: replace what was typed with the saved values.
  | { type: 'reset' }

// Compared the way the server stores them: it trims text and list items, and turns a blank optional note into null
// (which `valuesFrom` shows as ''). Comparing raw strings would leave "Tree down " dirty after the server saved
// "Tree down", blocking Approve for good.
function same(a: FormValues[FormField], b: FormValues[FormField]): boolean {
  if (Array.isArray(a) && Array.isArray(b)) {
    return a.length === b.length && a.every((item, i) => item.trim() === b[i].trim())
  }
  if (typeof a === 'string' && typeof b === 'string') return a.trim() === b.trim()
  return a === b
}

export function initialForm(values: FormValues): FormState {
  return { saved: values, current: values }
}

export function formReducer(state: FormState, action: FormAction): FormState {
  switch (action.type) {
    case 'edit':
      return { ...state, current: { ...state.current, [action.field]: action.value } }
    case 'server': {
      const current = { ...action.values }
      for (const field of FORM_FIELDS) {
        if (!same(state.current[field], state.saved[field])) {
          ;(current as Record<FormField, unknown>)[field] = state.current[field]
        }
      }
      return { saved: action.values, current }
    }
    case 'reset':
      return { ...state, current: state.saved }
  }
}

export function dirtyFields(state: FormState): FormField[] {
  return FORM_FIELDS.filter((field) => !same(state.current[field], state.saved[field]))
}

export function fieldErrors(values: FormValues): Partial<Record<FormField, string>> {
  const errors: Partial<Record<FormField, string>> = {}
  const tooLong = (limit: number) => `Keep it to ${limit} characters or fewer.`
  if (!values.title.trim()) errors.title = 'Give the order a title.'
  else if (values.title.length > LIMITS.title) errors.title = tooLong(LIMITS.title)
  if (!values.description.trim()) errors.description = 'Give the order a description.'
  else if (values.description.length > LIMITS.description) errors.description = tooLong(LIMITS.description)
  if (values.locationNote.length > LIMITS.locationNote) errors.locationNote = tooLong(LIMITS.locationNote)
  if (values.dispatcherNotes.length > LIMITS.dispatcherNotes) errors.dispatcherNotes = tooLong(LIMITS.dispatcherNotes)
  return errors
}

const optionalText = (value: string): string | null => (value.trim() ? value : null)

// Only the fields that changed, so the server adds only those to `edited_fields`.
export function updatePayload(state: FormState, base: { id: string; version: number }): UpdateWorkOrderRequest {
  const changes: WorkOrderFieldChanges = {}
  const { current } = state
  for (const field of dirtyFields(state)) {
    switch (field) {
      case 'locationNote':
        changes.locationNote = optionalText(current.locationNote)
        break
      case 'dispatcherNotes':
        changes.dispatcherNotes = optionalText(current.dispatcherNotes)
        break
      case 'equipment':
      case 'safetyNotes':
        changes[field] = [...current[field]]
        break
      default:
        changes[field] = current[field]
    }
  }
  return { ...base, ...changes }
}

export interface ApproveBlockInput {
  staleReason: StaleReason | null
  hasErrors: boolean
  dirty: boolean
}

// The design's ordered table: the first reason that applies is the one shown. (D14 cut the "Kept your version" row.)
export function approveBlockReason({ staleReason, hasErrors, dirty }: ApproveBlockInput): string | null {
  if (staleReason === 'INCIDENT_CHANGED') return 'Refresh the draft before approving.'
  if (staleReason) return "This draft can't be approved. Reject it."
  if (hasErrors) return 'Fix the highlighted field before approving.'
  if (dirty) return 'Save your changes before approving.'
  return null
}

export function saveBlockReason({ dirty, hasErrors }: { dirty: boolean; hasErrors: boolean }): string | null {
  if (!dirty) return 'There are no changes to save.'
  if (hasErrors) return 'Fix the highlighted field before saving.'
  return null
}

// Typed text is never overwritten or silently kept by a refresh.
export function refreshBlockReason(dirty: boolean): string | null {
  return dirty ? 'Save your changes before refreshing.' : null
}

export function crewLabel(value: string, options: readonly CrewOption[]): string {
  return options.find((option) => option.value === value)?.label ?? value
}

// "Copy my changes" on the conflict banner: each changed field, labelled, as plain text.
export function copyText(state: FormState, crewOptions: readonly CrewOption[]): string {
  return dirtyFields(state)
    .map((field) => {
      const label = FIELD_LABEL[field]
      const value = state.current[field]
      if (Array.isArray(value)) return [`${label}:`, ...value.map((item, i) => `${i + 1}. ${item}`)].join('\n')
      if (field === 'crewType') return `${label}: ${crewLabel(value, crewOptions)}`
      return `${label}: ${value}`
    })
    .join('\n')
}

// Words for the server's field names in a refresh's `changes`.
const CHANGE_WORD: Record<string, string> = {
  location_note: 'location note',
  crew_type: 'crew',
  safety_notes: 'safety notes',
  dispatcher_notes: 'notes for the crew',
  damage_type: 'damage type',
  priority_reasons: 'priority reasons',
  radius_m: 'location accuracy',
}

const changeWord = (field: string) => CHANGE_WORD[field] ?? field.replaceAll('_', ' ')

export function refreshToast(changes: RefreshChanges): string {
  const parts: string[] = []
  if (changes.updated.length > 0) parts.push(`updated: ${changes.updated.map(changeWord).join(', ')}.`)
  if (changes.kept.length > 0) parts.push(`Kept your edits to: ${changes.kept.map(changeWord).join(', ')}.`)
  if (parts.length === 0) return 'Draft refreshed — nothing needed updating.'
  return `Draft refreshed — ${parts.join(' ')}`
}
