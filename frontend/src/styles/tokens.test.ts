// @vitest-environment node
/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { COLOR_TOKEN_FALLBACKS } from './tokenColors'

// Read from disk: Vitest's CSS handling turns `tokens.css?raw` into an empty string.
const read = (relative: string) => readFileSync(new URL(relative, import.meta.url), 'utf8')
const tokensMd = read('../../../.planning/design/system/tokens.md')
const tokensCss = read('./tokens.css')

// Drift guard: every `--token` in the design system must exist in tokens.css with the same value.

function normalise(value: string): string {
  return value
    .trim()
    .toLowerCase()
    .replace(/\s+/g, ' ')
    .replace(/(\d)\s+(px|ms|s|vh|vw|%)\b/g, '$1$2')
    .replace(/\s*,\s*/g, ',')
    .replace(/\(\s+/g, '(')
    .replace(/\s+\)/g, ')')
    .replace(/(^|[^\d.])\.(\d)/g, '$10.$2')
    .replace(/'/g, '"')
}

function cells(row: string): string[] {
  return row
    .trim()
    .replace(/^\|/, '')
    .replace(/\|$/, '')
    .split('|')
    .map((cell) => cell.trim())
}

function tokenNames(cell: string): string[] {
  return [...cell.matchAll(/`(--[a-z0-9-]+)`/g)].map((match) => match[1])
}

function stripBackticks(cell: string): string {
  return cell.replace(/`/g, '').trim()
}

// Splits "16 / 20 / 32 px" or "45vh / 55vh" into one value per token, carrying a trailing unit to bare numbers.
function splitValues(value: string, count: number): string[] {
  const parts = value.split('/').map((part) => part.trim())
  if (parts.length !== count) return parts
  const unit = parts[parts.length - 1].match(/[\d.]\s*([a-z%]+)$/)?.[1] ?? ''
  return parts.map((part) => (/^[\d.]+$/.test(part) ? `${part}${unit}` : part))
}

type Expected = Map<string, string>

function parseTokensMd(md: string): Expected {
  const expected: Expected = new Map()
  const add = (name: string, value: string) => expected.set(name, normalise(value))
  const lines = md.split('\n')

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]

    // Bullet definitions: `--name: value` (shadows, font family, motion).
    for (const match of line.matchAll(/`(--[a-z0-9-]+):\s*([^`]+)`/g)) {
      add(match[1], match[2])
    }

    if (!line.trim().startsWith('|')) continue
    const row = cells(line)
    const separator = lines[i + 1] && /^\|[\s|:-]+\|$/.test(lines[i + 1].trim())

    // A header row made only of tokens (the spacing table): values are in the row after the separator.
    if (separator && row.every((cell) => tokenNames(cell).length === 1)) {
      const values = cells(lines[i + 2] ?? '')
      row.forEach((cell, index) => add(tokenNames(cell)[0], values[index] ?? ''))
      i += 2
      continue
    }

    const names = tokenNames(row[0] ?? '')
    if (names.length === 0 || row.length < 2) continue
    const raw = stripBackticks(row[1])

    // Type sizes: "12 px / 400" means a size token plus a weight token.
    if (names.length === 1 && names[0].startsWith('--text-') && /^\d+\s*px\s*\/\s*\d{3}$/.test(raw)) {
      const [size, weight] = raw.split('/').map((part) => part.trim())
      add(names[0], size)
      add(`${names[0]}-weight`, weight)
      continue
    }

    const values = splitValues(raw, names.length)
    names.forEach((name, index) => add(name, values[index] ?? ''))
  }
  return expected
}

function parseCss(css: string): Map<string, string> {
  const defined = new Map<string, string>()
  const withoutComments = css.replace(/\/\*[\s\S]*?\*\//g, '')
  for (const match of withoutComments.matchAll(/(--[a-z0-9-]+)\s*:\s*([^;]+);/g)) {
    defined.set(match[1], normalise(match[2]))
  }
  return defined
}

describe('tokens.css', () => {
  const expected = parseTokensMd(tokensMd)
  const defined = parseCss(tokensCss)

  it('finds the tokens in tokens.md', () => {
    // Sanity check on the parser itself, so a format change in tokens.md can't pass silently.
    expect(expected.size).toBeGreaterThan(90)
    expect(expected.get('--color-bg')).toBe('#f7f6f2')
    expect(expected.get('--space-12')).toBe('48px')
    expect(expected.get('--icon-lg')).toBe('32px')
    expect(expected.get('--map-h-tablet')).toBe('55vh')
    expect(expected.get('--text-xl-weight')).toBe('700')
    expect(expected.get('--shadow-md')).toBe('0 4px 12px rgba(27,31,35,0.12)')
    expect(expected.get('--duration-pulse')).toBe('1.5s')
  })

  it('defines every token from tokens.md with the same value', () => {
    const problems: string[] = []
    for (const [name, value] of expected) {
      const actual = defined.get(name)
      if (actual === undefined) problems.push(`${name} is missing (expected ${value})`)
      else if (actual !== value) problems.push(`${name} is ${actual}, expected ${value}`)
    }
    expect(problems).toEqual([])
  })
})

// Canvas pins and the MapLibre fallback style can't use var(): they read the tokens through readTokenColor, which
// keeps a copy of each value for when the stylesheet isn't loaded. Those copies must not drift from tokens.css.
describe('colour token fallbacks', () => {
  const defined = parseCss(tokensCss)

  it('match tokens.css exactly', () => {
    const problems: string[] = []
    for (const [name, fallback] of Object.entries(COLOR_TOKEN_FALLBACKS)) {
      const actual = defined.get(name)
      if (actual === undefined) problems.push(`${name} is not in tokens.css`)
      else if (actual !== normalise(fallback)) problems.push(`${name} falls back to ${fallback}, tokens.css has ${actual}`)
    }
    expect(problems).toEqual([])
  })
})
