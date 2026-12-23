import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../lib/api'
import { installFakeXhr, lastXhr } from '../test/fakeXhr'
import { buildReportFormData, createReport, type ReportInput } from './reports'

const ID = '0b6f9c1e-4a7d-4c0e-9d7b-2a1f3e5c6d70'
const SUBMITTED = '2026-12-22T22:31:00.000Z'

function entries(form: FormData): Record<string, FormDataEntryValue> {
  return Object.fromEntries(form.entries())
}

afterEach(() => {
  vi.useRealTimers()
})

describe('buildReportFormData', () => {
  it("sends location_source 'none' with no coordinates and leaves out absent fields", () => {
    const form = buildReportFormData({ clientSubmissionId: ID, text: 'Tree down', location: { kind: 'none' }, submittedAt: SUBMITTED })
    expect(entries(form)).toEqual({
      client_submission_id: ID,
      text: 'Tree down',
      location_source: 'none',
      submitted_at: SUBMITTED,
    })
  })

  it('sends GPS with its accuracy, numbers as strings', () => {
    const form = buildReportFormData({
      clientSubmissionId: ID,
      location: { kind: 'gps', point: [-121.8747, 37.6624], accuracyM: 12.5 },
      submittedAt: SUBMITTED,
    })
    expect(entries(form)).toMatchObject({
      location_source: 'gps',
      latitude: '37.6624',
      longitude: '-121.8747',
      accuracy_m: '12.5',
    })
  })

  it('sends a manual pin without an accuracy (the server sets it)', () => {
    const form = buildReportFormData({ clientSubmissionId: ID, location: { kind: 'manual', point: [-121.86, 37.67] }, submittedAt: SUBMITTED })
    const sent = entries(form)
    expect(sent).toMatchObject({ location_source: 'manual', latitude: '37.67', longitude: '-121.86' })
    expect(sent).not.toHaveProperty('accuracy_m')
  })

  it('sends exif_* only when they were read', () => {
    const withExif = buildReportFormData({
      clientSubmissionId: ID,
      text: 'x',
      location: { kind: 'none' },
      exif: { latitude: 37.66, longitude: -121.87, takenAt: '2026-12-22T22:30:05.000Z' },
      submittedAt: SUBMITTED,
    })
    expect(entries(withExif)).toMatchObject({
      exif_latitude: '37.66',
      exif_longitude: '-121.87',
      exif_taken_at: '2026-12-22T22:30:05.000Z',
    })

    const timeOnly = entries(
      buildReportFormData({ clientSubmissionId: ID, text: 'x', location: { kind: 'none' }, exif: { takenAt: SUBMITTED }, submittedAt: SUBMITTED }),
    )
    expect(timeOnly).toHaveProperty('exif_taken_at')
    expect(timeOnly).not.toHaveProperty('exif_latitude')
  })

  it('attaches the photo under "photo" with its file name, and leaves out blank text', () => {
    const photo = new Blob(['jpeg'], { type: 'image/jpeg' })
    const form = buildReportFormData({
      clientSubmissionId: ID,
      text: '   ',
      photo: { blob: photo, fileName: 'photo.jpg' },
      location: { kind: 'none' },
      submittedAt: SUBMITTED,
    })
    const file = form.get('photo') as File
    expect(file).toBeInstanceOf(File)
    expect(file.name).toBe('photo.jpg')
    expect(form.has('text')).toBe(false)
  })
})

describe('createReport', () => {
  const input: ReportInput = { clientSubmissionId: ID, text: 'Tree down', location: { kind: 'none' }, submittedAt: SUBMITTED }

  it('posts the form to /api/v1/reports and returns the receipt in camelCase', async () => {
    installFakeXhr()
    const onProgress = vi.fn()
    const promise = createReport(input, { onProgress })
    const xhr = lastXhr()
    expect(xhr.method).toBe('POST')
    expect(xhr.url).toBe('/api/v1/reports')
    expect(xhr.body).toBeInstanceOf(FormData)
    expect(xhr.requestHeaders).not.toHaveProperty('X-Intake-Passcode')
    xhr.progress(5, 10)
    xhr.respond(201, {
      report_id: 'r-1',
      client_submission_id: ID,
      status: 'received',
      location_source: 'exif',
      created_at: '2026-12-22T22:31:02Z',
    })
    await expect(promise).resolves.toEqual({
      reportId: 'r-1',
      clientSubmissionId: ID,
      status: 'received',
      locationSource: 'exif',
      createdAt: '2026-12-22T22:31:02Z',
    })
    expect(onProgress).toHaveBeenCalledWith(0.5)
  })

  it('sends the X-Intake-Passcode header when given a passcode', () => {
    installFakeXhr()
    void createReport(input, { passcode: 'storm-42' }).catch(() => undefined)
    expect(lastXhr().requestHeaders['X-Intake-Passcode']).toBe('storm-42')
  })

  it('rejects with the shared ApiError on a 4xx', async () => {
    installFakeXhr()
    const promise = createReport(input)
    lastXhr().respond(422, { error: { code: 'OUTSIDE_SERVICE_AREA', message: 'Outside', status: 422 } })
    await expect(promise).rejects.toMatchObject({ status: 422, code: 'OUTSIDE_SERVICE_AREA' })
    await expect(promise).rejects.toBeInstanceOf(ApiError)
  })
})
