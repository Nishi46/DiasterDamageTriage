import type { ErrorSummaryItem } from '../../../components/ui/ErrorSummary'
import { DEFAULT_ERROR_MESSAGE } from '../../../lib/api'
import type { FailedOutcome } from '../hooks/useSubmitReport'

// Design screen 4: which field a refused send belongs to, and the copy for it.

export interface FieldIds {
  photo: string
  text: string
  location: string
}

export interface RejectionView {
  // Shown in place under the field (the location section shows its own copy from the reducer).
  photoError?: string
  textError?: string
  outsideServiceArea: boolean
  items: ErrorSummaryItem[]
}

const FALLBACK = 'Something went wrong. Try again.'

const LOCATION_FIELDS = new Set(['latitude', 'longitude', 'accuracy_m', 'location_source'])

function megabytes(bytes: number): string {
  return `${Math.round(bytes / (1024 * 1024))} MB`
}

function serverMessage(message: string): string {
  return message && message !== DEFAULT_ERROR_MESSAGE ? message : FALLBACK
}

export function describeRejection(
  outcome: FailedOutcome | null,
  { townName, maxPhotoBytes, ids }: { townName: string; maxPhotoBytes: number; ids: FieldIds },
): RejectionView {
  const view: RejectionView = { outsideServiceArea: false, items: [] }
  if (!outcome) return view

  if (outcome.kind === 'passcodeInvalid') {
    // The passcode gate is task 54 (Feature 11). Until then a 401 can only mean a server set up for the hosted demo.
    view.items.push({ fieldId: '', message: "This demo needs an access code, and this version can't ask for one yet." })
    return view
  }
  if (outcome.kind !== 'rejected') return view

  if (outcome.status === 415) {
    view.photoError = "We couldn't read that photo. Choose a different one, or send without a photo."
    view.items.push({ fieldId: ids.photo, message: view.photoError })
    return view
  }
  if (outcome.status === 413) {
    view.photoError = `That photo is too large (over ${megabytes(maxPhotoBytes)}). Choose a different one.`
    view.items.push({ fieldId: ids.photo, message: view.photoError })
    return view
  }
  if (outcome.code === 'OUTSIDE_SERVICE_AREA') {
    view.outsideServiceArea = true
    view.items.push({
      fieldId: ids.location,
      message: `That spot is outside ${townName}. This prototype only covers ${townName}. Move the map to where the damage is.`,
    })
    return view
  }

  if (outcome.details.length === 0) {
    view.items.push({ fieldId: '', message: serverMessage(outcome.message) })
    return view
  }
  for (const detail of outcome.details) {
    const field = detail.field.replace(/^body\./, '')
    if (field === 'photo') {
      view.photoError ??= detail.message
      view.items.push({ fieldId: ids.photo, message: detail.message })
    } else if (field === 'text') {
      view.textError ??= detail.message
      view.items.push({ fieldId: ids.text, message: detail.message })
    } else if (LOCATION_FIELDS.has(field)) {
      view.items.push({ fieldId: ids.location, message: detail.message })
    } else {
      view.items.push({ fieldId: '', message: serverMessage(outcome.message) })
    }
  }
  return view
}
