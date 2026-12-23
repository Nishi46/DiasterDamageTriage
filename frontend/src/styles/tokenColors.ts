// Colour tokens needed outside CSS, where var() can't reach: canvas-drawn pins and the MapLibre fallback style.
// Each value is a copy of tokens.css, used only when the stylesheet isn't loaded (as in tests). tokens.test.ts
// fails if a copy drifts from tokens.css.
export const COLOR_TOKEN_FALLBACKS = {
  '--color-priority-high': '#b42318',
  '--color-priority-medium': '#b25e09',
  '--color-priority-low': '#3e6e8e',
  '--color-unclassified': '#6b7178',
  '--color-on-priority': '#ffffff',
  '--color-text': '#1b1f23',
  '--color-surface': '#ffffff',
  '--color-priority-high-bg': '#fdecea',
  '--color-priority-medium-bg': '#fff1e0',
  '--color-priority-medium-text': '#8a4a07',
  '--color-priority-low-bg': '#e8f0f6',
  '--color-priority-low-text': '#2f5670',
  '--color-surface-sunken': '#efede7',
  '--color-text-secondary': '#4a5159',
  '--color-danger': '#a41f14',
} as const

export type ColorToken = keyof typeof COLOR_TOKEN_FALLBACKS

export function readTokenColor(token: ColorToken): string {
  return getComputedStyle(document.documentElement).getPropertyValue(token).trim() || COLOR_TOKEN_FALLBACKS[token]
}
