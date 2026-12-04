import { useEffect, useState } from 'react'

export type ThemePreference = 'system' | 'dark' | 'light'
const STORAGE = 'tessel.theme'
const THEME_COLORS = { dark: '#0f1012', light: '#fbfaf8' }

function systemTheme(): 'dark' | 'light' {
  return window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'
}

export function readThemePreference(): ThemePreference {
  const saved = localStorage.getItem(STORAGE)
  return saved === 'dark' || saved === 'light' ? saved : 'system'
}

/** Theme is a device preference, so it lives in localStorage, not on the server. */
export function useTheme() {
  const [preference, setPreference] = useState<ThemePreference>(readThemePreference)

  useEffect(() => {
    const media = window.matchMedia('(prefers-color-scheme: light)')
    const apply = () => {
      const theme = preference === 'system' ? systemTheme() : preference
      document.documentElement.dataset.theme = theme
      document.querySelector('meta[name="theme-color"]')?.setAttribute('content', THEME_COLORS[theme])
    }
    apply()
    if (preference === 'system') localStorage.removeItem(STORAGE)
    else localStorage.setItem(STORAGE, preference)
    media.addEventListener('change', apply)
    return () => media.removeEventListener('change', apply)
  }, [preference])

  return { preference, setPreference }
}
