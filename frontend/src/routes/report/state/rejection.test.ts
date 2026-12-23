import { describe, expect, it } from 'vitest'
import { DEFAULT_ERROR_MESSAGE } from '../../../lib/api'
import type { FailedOutcome } from '../hooks/useSubmitReport'
import { describeRejection } from './rejection'

const ids = { photo: 'p', text: 't', location: 'l' }
const options = { townName: 'Pleasanton', maxPhotoBytes: 10 * 1024 * 1024, ids }

function rejected(status: number, extra: Partial<Extract<FailedOutcome, { kind: 'rejected' }>> = {}): FailedOutcome {
  return { kind: 'rejected', status, message: 'Server says no', details: [], ...extra }
}

describe('describeRejection', () => {
  it('nothing to show without a failure, or for a network failure', () => {
    expect(describeRejection(null, options).items).toEqual([])
    expect(describeRejection({ kind: 'networkFailed' }, options).items).toEqual([])
  })

  it('415 lands on the photo field', () => {
    const view = describeRejection(rejected(415), options)
    expect(view.photoError).toBe("We couldn't read that photo. Choose a different one, or send without a photo.")
    expect(view.items).toEqual([{ fieldId: 'p', message: view.photoError }])
  })

  it('413 lands on the photo field with the size limit', () => {
    const view = describeRejection(rejected(413), options)
    expect(view.photoError).toBe('That photo is too large (over 10 MB). Choose a different one.')
  })

  it('OUTSIDE_SERVICE_AREA names the town and flags the location', () => {
    const view = describeRejection(rejected(422, { code: 'OUTSIDE_SERVICE_AREA' }), options)
    expect(view.outsideServiceArea).toBe(true)
    expect(view.items).toEqual([
      {
        fieldId: 'l',
        message: 'That spot is outside Pleasanton. This prototype only covers Pleasanton. Move the map to where the damage is.',
      },
    ])
  })

  it('VALIDATION_ERROR maps details to fields', () => {
    const view = describeRejection(
      rejected(422, {
        code: 'VALIDATION_ERROR',
        details: [
          { field: 'text', message: 'Add a photo or a description.' },
          { field: 'accuracy_m', message: 'required when location_source is gps' },
          { field: 'submitted_at', message: 'Field required' },
        ],
      }),
      options,
    )
    expect(view.textError).toBe('Add a photo or a description.')
    expect(view.items).toEqual([
      { fieldId: 't', message: 'Add a photo or a description.' },
      { fieldId: 'l', message: 'required when location_source is gps' },
      { fieldId: '', message: 'Server says no' },
    ])
  })

  it("shows the server's message, or the design's fallback for the generic one", () => {
    expect(describeRejection(rejected(400), options).items).toEqual([{ fieldId: '', message: 'Server says no' }])
    expect(describeRejection(rejected(400, { message: DEFAULT_ERROR_MESSAGE }), options).items).toEqual([
      { fieldId: '', message: 'Something went wrong. Try again.' },
    ])
  })

  it('a refused passcode gets an honest summary line', () => {
    expect(describeRejection({ kind: 'passcodeInvalid' }, options).items).toHaveLength(1)
  })
})
