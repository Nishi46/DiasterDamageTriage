/// <reference types="node" />
// The fixture src/test/fixtures/exif-gps.jpg was made once with Pillow (from backend/):
//   uv run python -c "from PIL import Image; img = Image.new('RGB', (64, 48)); exif = Image.Exif();
//     gps = exif.get_ifd(0x8825); gps[1] = 'N'; gps[2] = (37.0, 39.0, 44.64); gps[3] = 'W';
//     gps[4] = (121.0, 52.0, 28.92); ex = exif.get_ifd(0x8769); ex[0x9003] = '2026:12:22 14:30:05';
//     ex[0x9011] = '-08:00'; img.save('../frontend/src/test/fixtures/exif-gps.jpg', exif=exif)"
// It holds GPS 37.6624, -121.8747 and DateTimeOriginal 14:30:05 at -08:00.
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import {
  PhotoTooLarge,
  exifTakenAtToIso,
  fitWithin,
  prepareImage,
  readExif,
  type DecodedImage,
  type PrepareImageDeps,
} from './prepareImage'

const MB = 1024 * 1024
const fixturePath = resolve(__dirname, '../../test/fixtures/exif-gps.jpg')

function fixtureFile(): File {
  return new File([readFileSync(fixturePath)], 'IMG_0001.jpg', { type: 'image/jpeg' })
}

function bigFile(bytes: number, name = 'IMG_0002.heic'): File {
  return new File([new Uint8Array(bytes)], name, { type: 'image/heic' })
}

function deps(overrides: Partial<PrepareImageDeps> = {}): PrepareImageDeps {
  return {
    decode: vi.fn(async (): Promise<DecodedImage> => ({ width: 4032, height: 3024, source: {} as CanvasImageSource })),
    encode: vi.fn(async (_image: DecodedImage, width: number, height: number) => new Blob([new Uint8Array(width + height)], { type: 'image/jpeg' })),
    readExif: vi.fn(async () => null),
    ...overrides,
  }
}

describe('fitWithin', () => {
  it('shrinks landscape so the longest side is the limit', () => {
    expect(fitWithin(4032, 3024, 1600)).toEqual({ width: 1600, height: 1200 })
  })

  it('shrinks portrait by its height', () => {
    expect(fitWithin(3024, 4032, 1600)).toEqual({ width: 1200, height: 1600 })
  })

  it('leaves small images as they are', () => {
    expect(fitWithin(800, 600, 1600)).toEqual({ width: 800, height: 600 })
  })

  it('never rounds a side to zero', () => {
    expect(fitWithin(10000, 1, 1600)).toEqual({ width: 1600, height: 1 })
  })
})

describe('exifTakenAtToIso', () => {
  it('uses the offset when the photo has one', () => {
    expect(exifTakenAtToIso('2026:12:22 14:30:05', '-08:00')).toBe('2026-12-22T22:30:05.000Z')
  })

  it("reads a time without an offset in the phone's own time zone", () => {
    expect(exifTakenAtToIso('2026:12:22 14:30:05', undefined)).toBe(new Date(2026, 11, 22, 14, 30, 5).toISOString())
  })

  it('returns undefined for a malformed value', () => {
    expect(exifTakenAtToIso('yesterday', undefined)).toBeUndefined()
    expect(exifTakenAtToIso(undefined, undefined)).toBeUndefined()
  })
})

describe('readExif', () => {
  it('reads GPS and the capture time from the original file', async () => {
    const exif = await readExif(fixtureFile())
    expect(exif?.latitude).toBeCloseTo(37.6624, 4)
    expect(exif?.longitude).toBeCloseTo(-121.8747, 4)
    expect(exif?.takenAt).toBe('2026-12-22T22:30:05.000Z')
  })

  it('returns null for a file with no EXIF', async () => {
    expect(await readExif(new File(['not an image'], 'a.txt'))).toBeNull()
  })
})

describe('prepareImage', () => {
  it('shrinks to at most 1,600 px on the longest side and keeps the EXIF GPS read from the original', async () => {
    const file = fixtureFile()
    const d = deps({ readExif })
    const prepared = await prepareImage(file, { maxBytes: 10 * MB }, d)

    expect(prepared.kind).toBe('resized')
    expect(d.encode).toHaveBeenCalledWith(expect.anything(), 1600, 1200)
    expect(d.decode).toHaveBeenCalledWith(file)
    expect(prepared.blob.type).toBe('image/jpeg')
    expect(prepared.fileName).toBe('photo.jpg')
    expect(prepared.exif?.latitude).toBeCloseTo(37.6624, 4)
    expect(prepared.sizeBytes).toBe(prepared.blob.size)
  })

  it('sends the original when the browser cannot decode it and it is within the limit', async () => {
    const file = bigFile(3 * MB)
    const prepared = await prepareImage(file, { maxBytes: 10 * MB }, deps({ decode: vi.fn(async () => Promise.reject(new Error('HEIC'))) }))
    expect(prepared).toMatchObject({ kind: 'original', blob: file, fileName: 'IMG_0002.heic', sizeBytes: 3 * MB })
  })

  it('rejects an undecodable 11 MB original as too large', async () => {
    const file = bigFile(11 * MB)
    await expect(
      prepareImage(file, { maxBytes: 10 * MB }, deps({ decode: vi.fn(async () => Promise.reject(new Error('HEIC'))) })),
    ).rejects.toBeInstanceOf(PhotoTooLarge)
  })

  it('falls back to the original when encoding fails', async () => {
    const file = bigFile(2 * MB, 'IMG_0003.jpg')
    const prepared = await prepareImage(file, { maxBytes: 10 * MB }, deps({ encode: vi.fn(async () => Promise.reject(new Error('canvas'))) }))
    expect(prepared.kind).toBe('original')
  })

  it('still returns the photo when reading EXIF throws', async () => {
    const prepared = await prepareImage(fixtureFile(), { maxBytes: 10 * MB }, deps({ readExif: vi.fn(async () => Promise.reject(new Error('bad'))) }))
    expect(prepared.exif).toBeNull()
  })
})
