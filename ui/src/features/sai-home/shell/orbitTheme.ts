import type { PartId } from './useHomeLive'

export type Theme = 'sai' | 'ocean' | 'neon'

export const PALETTES: Record<Theme, Record<PartId, string>> = {
  sai: { knowledge: '#a99bff', sources: '#7c93ff', memory: '#c9a26a', experience: '#e08b8b', projects: '#6fae8f', skills: '#57d3c4' },
  ocean: { knowledge: '#57d3c4', sources: '#4fa8e0', memory: '#e0a458', experience: '#7c93ff', projects: '#8fd18f', skills: '#7fe0c8' },
  neon: { knowledge: '#ff4fd8', sources: '#36e0ff', memory: '#ffd23b', experience: '#a77bff', projects: '#3bff9e', skills: '#b6ff3b' },
}

const KEY = 'sai.home.theme'

// Read once: callers run on every render (once per chat message).
let cached: Theme | null = null

export function readTheme(): Theme {
  if (cached) return cached
  try {
    const v = localStorage.getItem(KEY)
    cached = v === 'ocean' || v === 'neon' ? v : 'sai'
  } catch {
    cached = 'sai'
  }
  return cached
}

export function writeTheme(theme: Theme) {
  cached = theme
  try {
    localStorage.setItem(KEY, theme)
  } catch {
    /* private window: the theme resets next visit */
  }
}
