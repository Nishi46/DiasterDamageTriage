import { vi } from 'vitest'

// jsdom's Blob doesn't survive Node's URL.createObjectURL. Components only need a string to put in `src`.
export function stubObjectUrls() {
  let n = 0
  const create = vi.spyOn(URL, 'createObjectURL').mockImplementation(() => `blob:test/${++n}`)
  const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined)
  return { create, revoke }
}
