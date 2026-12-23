import exifr from 'exifr'

// The phone shrinks the photo before upload so it sends fast on a weak signal (spec requirement 3).
export const PHOTO_MAX_SIDE_PX = 1600
const JPEG_QUALITY = 0.8

export interface PhotoExif {
  latitude?: number
  longitude?: number
  // ISO 8601 UTC.
  takenAt?: string
}

export interface PreparedImage {
  // 'original' means the browser couldn't decode it (for example HEIC); the server will.
  kind: 'resized' | 'original'
  blob: Blob
  fileName: string
  sizeBytes: number
  exif: PhotoExif | null
}

export interface DecodedImage {
  width: number
  height: number
  source: CanvasImageSource
  close?: () => void
}

export interface PrepareImageDeps {
  decode: (file: File) => Promise<DecodedImage>
  encode: (image: DecodedImage, width: number, height: number) => Promise<Blob>
  readExif: (file: File) => Promise<PhotoExif | null>
}

export class PhotoTooLarge extends Error {
  readonly sizeBytes: number

  constructor(sizeBytes: number) {
    super('This photo is too large to send.')
    this.name = 'PhotoTooLarge'
    this.sizeBytes = sizeBytes
  }
}

export function fitWithin(width: number, height: number, maxSide: number): { width: number; height: number } {
  const longest = Math.max(width, height)
  if (longest <= maxSide) return { width, height }
  const scale = maxSide / longest
  return { width: Math.max(1, Math.round(width * scale)), height: Math.max(1, Math.round(height * scale)) }
}

const EXIF_DATE = /^(\d{4}):(\d{2}):(\d{2}) (\d{2}):(\d{2}):(\d{2})$/
const EXIF_OFFSET = /^[+-]\d{2}:\d{2}$/

// EXIF times have no zone unless OffsetTimeOriginal is set. Without one, the phone's own zone is the best guess:
// the resident is standing in the town.
export function exifTakenAtToIso(value: unknown, offset: unknown): string | undefined {
  if (typeof value !== 'string') return undefined
  const match = EXIF_DATE.exec(value.trim())
  if (!match) return undefined
  const [, y, mo, d, h, mi, s] = match
  const date =
    typeof offset === 'string' && EXIF_OFFSET.test(offset)
      ? new Date(`${y}-${mo}-${d}T${h}:${mi}:${s}${offset}`)
      : new Date(Number(y), Number(mo) - 1, Number(d), Number(h), Number(mi), Number(s))
  return Number.isNaN(date.getTime()) ? undefined : date.toISOString()
}

function finite(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isFinite(value) ? value : undefined
}

// Read from the original file: shrinking through a canvas drops all EXIF.
export async function readExif(file: File): Promise<PhotoExif | null> {
  let raw: Record<string, unknown> | undefined
  try {
    raw = await exifr.parse(await file.arrayBuffer(), {
      gps: true,
      reviveValues: false,
      pick: ['DateTimeOriginal', 'OffsetTimeOriginal', 'GPSLatitude', 'GPSLongitude', 'GPSLatitudeRef', 'GPSLongitudeRef'],
    })
  } catch {
    // Not an image exifr knows, or no EXIF block: the photo is still usable without it.
    return null
  }
  if (!raw) return null
  const latitude = finite(raw.latitude)
  const longitude = finite(raw.longitude)
  const hasPoint = latitude !== undefined && longitude !== undefined
  const takenAt = exifTakenAtToIso(raw.DateTimeOriginal, raw.OffsetTimeOriginal)
  if (!hasPoint && !takenAt) return null
  return { ...(hasPoint ? { latitude, longitude } : {}), ...(takenAt ? { takenAt } : {}) }
}

async function decodeInBrowser(file: File): Promise<DecodedImage> {
  // 'from-image' applies the EXIF orientation once; never rotate by hand as well (double rotation on old iOS).
  const bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' })
  return { width: bitmap.width, height: bitmap.height, source: bitmap, close: () => bitmap.close() }
}

async function encodeInBrowser(image: DecodedImage, width: number, height: number): Promise<Blob> {
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const context = canvas.getContext('2d')
  if (!context) throw new Error('No 2D canvas context')
  context.drawImage(image.source, 0, 0, width, height)
  return new Promise<Blob>((resolve, reject) => {
    canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error('Canvas encode failed'))), 'image/jpeg', JPEG_QUALITY)
  })
}

export const browserImageDeps: PrepareImageDeps = { decode: decodeInBrowser, encode: encodeInBrowser, readExif }

export async function prepareImage(
  file: File,
  { maxBytes, maxSide = PHOTO_MAX_SIDE_PX }: { maxBytes: number; maxSide?: number },
  deps: PrepareImageDeps = browserImageDeps,
): Promise<PreparedImage> {
  const exif = await deps.readExif(file).catch(() => null)

  let decoded: DecodedImage | undefined
  try {
    decoded = await deps.decode(file)
    const { width, height } = fitWithin(decoded.width, decoded.height, maxSide)
    const blob = await deps.encode(decoded, width, height)
    if (blob.size <= maxBytes) {
      return { kind: 'resized', blob, fileName: 'photo.jpg', sizeBytes: blob.size, exif }
    }
  } catch {
    // Fall through: the server can decode formats the browser can't (HEIC), so send the original if it fits.
  } finally {
    decoded?.close?.()
  }

  if (file.size > maxBytes) throw new PhotoTooLarge(file.size)
  return { kind: 'original', blob: file, fileName: file.name || 'photo', sizeBytes: file.size, exif }
}
