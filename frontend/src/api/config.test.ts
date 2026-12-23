import { describe, expect, it, vi } from 'vitest'
import { ApiError } from '../lib/api'
import { getConfig, parseAppConfig } from './config'

const wire = {
  town_name: 'Pleasanton',
  town_bbox: [-121.95, 37.61, -121.8, 37.71],
  town_center: [-121.8747, 37.6624],
  passcode_required: true,
  voice_enabled: false,
  good_accuracy_m: 100,
  max_photo_bytes: 10485760,
  max_text_length: 2000,
}

describe('getConfig', () => {
  it('GETs /api/v1/config with the signal and returns the parsed config', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(wire), { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    const controller = new AbortController()

    await expect(getConfig(controller.signal)).resolves.toEqual({
      townName: 'Pleasanton',
      townBbox: [-121.95, 37.61, -121.8, 37.71],
      townCenter: [-121.8747, 37.6624],
      passcodeRequired: true,
      voiceEnabled: false,
      goodAccuracyM: 100,
      maxPhotoBytes: 10485760,
      maxTextLength: 2000,
    })
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/v1/config')
    expect(init.signal).toBe(controller.signal)
  })

  it('rejects with an ApiError when the body is unusable', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ town_name: 'X' }), { status: 200 })))

    await expect(getConfig()).rejects.toBeInstanceOf(ApiError)
  })
})

describe('parseAppConfig', () => {
  it('falls back safely when optional fields are missing or the wrong type', () => {
    expect(
      parseAppConfig({
        townName: 'Pleasanton',
        townBbox: [-121.95, 37.61, -121.8, 37.71],
        townCenter: [-121.8747, 37.6624],
        passcodeRequired: 'yes',
      }),
    ).toEqual({
      townName: 'Pleasanton',
      townBbox: [-121.95, 37.61, -121.8, 37.71],
      townCenter: [-121.8747, 37.6624],
      passcodeRequired: false,
      voiceEnabled: false,
      goodAccuracyM: 100,
      maxPhotoBytes: 10485760,
      maxTextLength: 2000,
    })
  })

  it.each([
    ['no body', undefined],
    ['an empty town name', { townName: ' ', townBbox: [0, 0, 1, 1], townCenter: [0.5, 0.5] }],
    ['a short bbox', { townName: 'T', townBbox: [0, 0, 1], townCenter: [0.5, 0.5] }],
    ['an inverted bbox', { townName: 'T', townBbox: [1, 1, 0, 0], townCenter: [0.5, 0.5] }],
    ['a non-numeric centre', { townName: 'T', townBbox: [0, 0, 1, 1], townCenter: ['a', 0] }],
  ])('returns null for %s', (_, raw) => {
    expect(parseAppConfig(raw)).toBeNull()
  })
})
