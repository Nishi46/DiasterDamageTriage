function isPlainObject(value: unknown): value is Record<string, unknown> {
  if (value === null || typeof value !== 'object') return false
  const proto: unknown = Object.getPrototypeOf(value)
  return proto === Object.prototype || proto === null
}

function convertKeys(value: unknown, convertKey: (key: string) => string): unknown {
  if (Array.isArray(value)) {
    return value.map((item) => convertKeys(item, convertKey))
  }
  // Dates, Files, Blobs and other class instances pass through untouched.
  if (!isPlainObject(value)) return value
  return Object.fromEntries(
    Object.entries(value).map(([key, nested]) => [convertKey(key), convertKeys(nested, convertKey)]),
  )
}

export function snakeToCamel(key: string): string {
  return key.replace(/_([a-z0-9])/g, (_, char: string) => char.toUpperCase())
}

export function camelToSnake(key: string): string {
  return key.replace(/[A-Z]/g, (char) => `_${char.toLowerCase()}`)
}

export function keysToCamel<T = unknown>(value: unknown): T {
  return convertKeys(value, snakeToCamel) as T
}

export function keysToSnake<T = unknown>(value: unknown): T {
  return convertKeys(value, camelToSnake) as T
}
