import { afterEach, describe, expect, it } from 'vitest'
import { COLOR_TOKEN_FALLBACKS, readTokenColor } from './tokenColors'

afterEach(() => {
  document.documentElement.style.removeProperty('--color-surface-sunken')
})

describe('readTokenColor', () => {
  it('reads the CSS custom property when the stylesheet defines it', () => {
    document.documentElement.style.setProperty('--color-surface-sunken', ' #123456 ')
    expect(readTokenColor('--color-surface-sunken')).toBe('#123456')
  })

  it('falls back to the copy of tokens.css when the property is missing, as in tests', () => {
    expect(readTokenColor('--color-surface-sunken')).toBe(COLOR_TOKEN_FALLBACKS['--color-surface-sunken'])
  })
})
