import { describe, expect, it } from 'vitest'
import { CREW_OPTIONS, makeWorkOrder } from '../test/workOrderFixtures'
import {
  LIMITS,
  approveBlockReason,
  copyText,
  dirtyFields,
  fieldErrors,
  formReducer,
  initialForm,
  refreshBlockReason,
  refreshToast,
  saveBlockReason,
  updatePayload,
  valuesFrom,
} from './workOrderForm'

const saved = valuesFrom(makeWorkOrder())

describe('valuesFrom', () => {
  it('turns nulls into empty strings', () => {
    expect(saved.dispatcherNotes).toBe('')
    expect(valuesFrom(makeWorkOrder({ locationNote: null })).locationNote).toBe('')
  })
})

describe('formReducer', () => {
  it('tracks edits against the saved values', () => {
    const state = formReducer(initialForm(saved), { type: 'edit', field: 'title', value: 'New title' })
    expect(dirtyFields(state)).toEqual(['title'])
  })

  it('keeps unsaved edits when new server values arrive, and takes the rest', () => {
    let state = formReducer(initialForm(saved), { type: 'edit', field: 'title', value: 'Mine' })
    state = formReducer(state, { type: 'server', values: { ...saved, title: 'Theirs', description: 'Rebuilt' } })
    expect(state.current.title).toBe('Mine')
    expect(state.current.description).toBe('Rebuilt')
    expect(state.saved.title).toBe('Theirs')
  })

  it('clears dirtiness when the server echoes the saved edit', () => {
    let state = formReducer(initialForm(saved), { type: 'edit', field: 'equipment', value: ['Chainsaw'] })
    state = formReducer(state, { type: 'server', values: { ...saved, equipment: ['Chainsaw'] } })
    expect(dirtyFields(state)).toEqual([])
  })

  it('reset discards edits', () => {
    let state = formReducer(initialForm(saved), { type: 'edit', field: 'title', value: 'Mine' })
    state = formReducer(state, { type: 'reset' })
    expect(dirtyFields(state)).toEqual([])
  })

  it('a saved edit with a trailing space is clean once the server echoes the trimmed text', () => {
    let state = formReducer(initialForm(saved), { type: 'edit', field: 'title', value: 'Tree down ' })
    expect(dirtyFields(state)).toEqual(['title'])
    // The server trims what it stores.
    state = formReducer(state, { type: 'server', values: { ...saved, title: 'Tree down' } })
    expect(dirtyFields(state)).toEqual([])
    expect(approveBlockReason({ staleReason: null, hasErrors: false, dirty: dirtyFields(state).length > 0 })).toBeNull()
  })

  it('a whitespace-only note is the same as no note', () => {
    let state = formReducer(initialForm(saved), { type: 'edit', field: 'dispatcherNotes', value: '   ' })
    expect(dirtyFields(state)).toEqual([])
    state = formReducer(state, { type: 'server', values: valuesFrom(makeWorkOrder({ dispatcherNotes: null })) })
    expect(dirtyFields(state)).toEqual([])
  })

  it('clearing a note to spaces is a change, sent as null', () => {
    const withNote = valuesFrom(makeWorkOrder({ dispatcherNotes: 'Call first' }))
    let state = formReducer(initialForm(withNote), { type: 'edit', field: 'dispatcherNotes', value: '  ' })
    expect(dirtyFields(state)).toEqual(['dispatcherNotes'])
    expect(updatePayload(state, { id: 'w', version: 1 }).dispatcherNotes).toBeNull()
    state = formReducer(state, { type: 'server', values: valuesFrom(makeWorkOrder({ dispatcherNotes: null })) })
    expect(dirtyFields(state)).toEqual([])
  })

  it('list items compare trimmed, as the server stores them', () => {
    let state = formReducer(initialForm(saved), {
      type: 'edit',
      field: 'equipment',
      value: [...saved.equipment, 'cones '],
    })
    state = formReducer(state, { type: 'server', values: { ...saved, equipment: [...saved.equipment, 'cones'] } })
    expect(dirtyFields(state)).toEqual([])
  })

  it('an edit back to the saved value is not dirty', () => {
    let state = formReducer(initialForm(saved), { type: 'edit', field: 'title', value: 'x' })
    state = formReducer(state, { type: 'edit', field: 'title', value: saved.title })
    expect(dirtyFields(state)).toEqual([])
  })
})

describe('fieldErrors', () => {
  it('has none for the saved order', () => {
    expect(fieldErrors(saved)).toEqual({})
  })

  it('needs a title and a description', () => {
    expect(fieldErrors({ ...saved, title: '  ', description: '' })).toEqual({
      title: 'Give the order a title.',
      description: 'Give the order a description.',
    })
  })

  it('names each limit', () => {
    const errors = fieldErrors({
      ...saved,
      title: 'x'.repeat(LIMITS.title + 1),
      description: 'x'.repeat(LIMITS.description + 1),
      locationNote: 'x'.repeat(LIMITS.locationNote + 1),
      dispatcherNotes: 'x'.repeat(LIMITS.dispatcherNotes + 1),
    })
    expect(errors).toEqual({
      title: 'Keep it to 120 characters or fewer.',
      description: 'Keep it to 2000 characters or fewer.',
      locationNote: 'Keep it to 300 characters or fewer.',
      dispatcherNotes: 'Keep it to 1000 characters or fewer.',
    })
  })

  it('allows the limit exactly', () => {
    expect(fieldErrors({ ...saved, title: 'x'.repeat(LIMITS.title) })).toEqual({})
  })
})

describe('updatePayload', () => {
  it('holds only changed fields, with the version', () => {
    let state = formReducer(initialForm(saved), { type: 'edit', field: 'description', value: 'Edited' })
    state = formReducer(state, { type: 'edit', field: 'safetyNotes', value: ['Stay back'] })
    expect(updatePayload(state, { id: 'w1', version: 2 })).toEqual({
      id: 'w1',
      version: 2,
      description: 'Edited',
      safetyNotes: ['Stay back'],
    })
  })

  it('sends null to clear an optional text field', () => {
    const state = formReducer(initialForm(saved), { type: 'edit', field: 'locationNote', value: '   ' })
    expect(updatePayload(state, { id: 'w1', version: 2 })).toEqual({ id: 'w1', version: 2, locationNote: null })
  })
})

describe('block reasons', () => {
  const base = { staleReason: null, hasErrors: false, dirty: false }

  it('approve: stale (changed) wins over everything', () => {
    expect(approveBlockReason({ staleReason: 'INCIDENT_CHANGED', hasErrors: true, dirty: true })).toBe(
      'Refresh the draft before approving.',
    )
  })

  it('approve: merged or closed says reject', () => {
    const text = "This draft can't be approved. Reject it."
    expect(approveBlockReason({ ...base, staleReason: 'INCIDENT_MERGED', hasErrors: true })).toBe(text)
    expect(approveBlockReason({ ...base, staleReason: 'INCIDENT_CLOSED' })).toBe(text)
  })

  it('approve: a field error comes before unsaved changes', () => {
    expect(approveBlockReason({ ...base, hasErrors: true, dirty: true })).toBe(
      'Fix the highlighted field before approving.',
    )
  })

  it('approve: unsaved changes', () => {
    expect(approveBlockReason({ ...base, dirty: true })).toBe('Save your changes before approving.')
  })

  it('approve: nothing in the way', () => {
    expect(approveBlockReason(base)).toBeNull()
  })

  it('save: needs a change and no errors', () => {
    expect(saveBlockReason({ dirty: false, hasErrors: false })).toBe('There are no changes to save.')
    expect(saveBlockReason({ dirty: true, hasErrors: true })).toBe('Fix the highlighted field before saving.')
    expect(saveBlockReason({ dirty: true, hasErrors: false })).toBeNull()
  })

  it('refresh: blocked while unsaved', () => {
    expect(refreshBlockReason(true)).toBe('Save your changes before refreshing.')
    expect(refreshBlockReason(false)).toBeNull()
  })
})

describe('copyText', () => {
  it('labels each changed field, lists numbered, crew in words', () => {
    let state = formReducer(initialForm(saved), { type: 'edit', field: 'title', value: 'New title' })
    state = formReducer(state, { type: 'edit', field: 'crewType', value: 'road_crew' })
    state = formReducer(state, { type: 'edit', field: 'equipment', value: ['Saw', 'Cones'] })
    expect(copyText(state, CREW_OPTIONS)).toBe('Title: New title\nCrew: Road crew\nEquipment:\n1. Saw\n2. Cones')
  })
})

describe('refreshToast', () => {
  it('names updated and kept fields in words', () => {
    expect(refreshToast({ updated: ['description', 'hazards', 'priority'], kept: ['location_note'] })).toBe(
      'Draft refreshed — updated: description, hazards, priority. Kept your edits to: location note.',
    )
  })

  it('says when nothing needed updating', () => {
    expect(refreshToast({ updated: [], kept: [] })).toBe('Draft refreshed — nothing needed updating.')
  })

  it('shows an unknown field name with spaces', () => {
    expect(refreshToast({ updated: ['some_new_field'], kept: [] })).toBe('Draft refreshed — updated: some new field.')
  })
})
