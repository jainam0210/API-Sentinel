import { useCallback, useEffect, useState } from 'react'

export type Theme = 'light' | 'dark'

export const themeKey = 'api-sentinel-theme'
const darkQuery = '(prefers-color-scheme: dark)'

/** The remembered choice, or null when none was made or storage is unavailable. */
export function storedTheme(): Theme | null {
  try {
    const choice = window.localStorage.getItem(themeKey)
    return choice === 'light' || choice === 'dark' ? choice : null
  } catch {
    return null
  }
}

function remember(theme: Theme) {
  try {
    window.localStorage.setItem(themeKey, theme)
  } catch {
    // Storage can be disabled or full. The choice then lasts for this page only.
  }
}

function system(): MediaQueryList | undefined {
  try {
    return typeof window.matchMedia === 'function' ? window.matchMedia(darkQuery) : undefined
  } catch {
    return undefined
  }
}

export const systemTheme = (): Theme => system()?.matches ? 'dark' : 'light'
export const initialTheme = (): Theme => storedTheme() ?? systemTheme()

export function applyTheme(theme: Theme) {
  const root = document.documentElement
  root.dataset.theme = theme
  root.style.colorScheme = theme
}

/** Follows the system setting until the person picks a theme, then keeps that choice. */
export function useTheme() {
  const [theme, setTheme] = useState(initialTheme)
  const [chosen, setChosen] = useState(() => storedTheme() !== null)
  useEffect(() => applyTheme(theme), [theme])
  useEffect(() => {
    const media = system()
    if (chosen || !media) return
    const follow = (event: MediaQueryListEvent) => setTheme(event.matches ? 'dark' : 'light')
    media.addEventListener('change', follow)
    return () => media.removeEventListener('change', follow)
  }, [chosen])
  const toggle = useCallback(() => {
    const next = theme === 'dark' ? 'light' : 'dark'
    remember(next)
    setTheme(next)
    setChosen(true)
  }, [theme])
  return { theme, toggle }
}
