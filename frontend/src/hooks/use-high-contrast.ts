import { useEffect, useState } from 'react'

const STORAGE_KEY = 'courtside:high-contrast'

function readStoredPreference(): boolean | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    return raw === null ? null : raw === 'true'
  } catch {
    return null
  }
}

/** Outdoor/sports-hall glare mode: boosts faint text and borders to near-solid and drops the
    chrome blur that otherwise washes out under direct sun. Defaults to the OS's
    `prefers-contrast: more` when the person hasn't chosen explicitly, then remembers whatever
    they pick from then on (this is a glare preference, not a vision preference, so it shouldn't
    silently flip back the next time the OS setting is read). Applied via a `data-contrast`
    attribute on `<html>` rather than a class so the CSS side (index.css) can target it with one
    attribute selector regardless of which element renders first. */
export function useHighContrast(): [boolean, () => void] {
  const [enabled, setEnabled] = useState(() => {
    const stored = readStoredPreference()
    if (stored !== null) return stored
    return typeof window !== 'undefined' && window.matchMedia('(prefers-contrast: more)').matches
  })

  useEffect(() => {
    if (enabled) document.documentElement.setAttribute('data-contrast', 'high')
    else document.documentElement.removeAttribute('data-contrast')
  }, [enabled])

  const toggle = () => {
    setEnabled((prev) => {
      const next = !prev
      try {
        localStorage.setItem(STORAGE_KEY, String(next))
      } catch {
        // Private browsing / storage blocked -- the toggle still works for this session.
      }
      return next
    })
  }

  return [enabled, toggle]
}
