import { uploadMultipart } from '../lib/upload'
import type { PhotoExif } from '../lib/image/prepareImage'
import type { ChosenLocation } from '../routes/report/state/location'

// POST /api/v1/reports (spec: report-intake). The getReportStatus call for confirmation polling (task 46) arrives
// in W2 with the status endpoint.

export type ReportLocationSource = 'gps' | 'exif' | 'manual' | 'landmark' | 'none'

export interface ReportReceipt {
  reportId: string
  clientSubmissionId: string
  status: string
  // What the server stored. 'exif' means the server placed it from the photo.
  locationSource: ReportLocationSource
  createdAt: string
}

export interface ReportInput {
  clientSubmissionId: string
  text?: string
  photo?: { blob: Blob; fileName: string }
  location: ChosenLocation
  exif?: PhotoExif | null
  // ISO 8601 UTC, the phone's clock.
  submittedAt: string
}

export interface CreateReportOptions {
  // Contracts R11. Unused until the passcode gate (task 54); the header seam is here already.
  passcode?: string
  onProgress?: (fraction: number) => void
  signal?: AbortSignal
}

// Keys are written snake_case by hand: FormData isn't run through the JSON key converter.
export function buildReportFormData(input: ReportInput): FormData {
  const form = new FormData()
  form.append('client_submission_id', input.clientSubmissionId)

  const text = input.text?.trim()
  if (text) form.append('text', text)
  if (input.photo) form.append('photo', new File([input.photo.blob], input.photo.fileName, { type: input.photo.blob.type }))

  const { location } = input
  form.append('location_source', location.kind)
  if (location.kind !== 'none') {
    const [lon, lat] = location.point
    form.append('latitude', String(lat))
    form.append('longitude', String(lon))
    if (location.kind === 'gps') form.append('accuracy_m', String(location.accuracyM))
  }

  const exif = input.exif
  if (exif?.latitude !== undefined && exif.longitude !== undefined) {
    form.append('exif_latitude', String(exif.latitude))
    form.append('exif_longitude', String(exif.longitude))
  }
  if (exif?.takenAt) form.append('exif_taken_at', exif.takenAt)

  form.append('submitted_at', input.submittedAt)
  return form
}

export function createReport(input: ReportInput, options: CreateReportOptions = {}): Promise<ReportReceipt> {
  const headers: Record<string, string> = options.passcode ? { 'X-Intake-Passcode': options.passcode } : {}
  return uploadMultipart<ReportReceipt>('/api/v1/reports', buildReportFormData(input), {
    headers,
    onProgress: options.onProgress,
    signal: options.signal,
  })
}
