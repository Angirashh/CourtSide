import { useEffect, useState } from 'react'
import { usePrefersReducedMotion } from '@/hooks/use-reduced-motion'
import { cn } from '@/lib/utils'

const INTRO_PLAYED_KEY = 'courtside:intro-played'
const INTRO_HOLD_MS = 1600
const FADE_OUT_MS = 200

/** Whether the branded entrance should play: at most once per browser session, and never under
 * reduced motion (the static logo stands in instead). Call once per page that can open the
 * intro -- the session key is written from an effect (not during render, so it stays a pure
 * read at render time) immediately on mount, so a second page mounting in the same session
 * (e.g. the landing page and the auth page both being session-first entry points) won't also
 * think it should play. */
export function useShouldPlayIntro(): boolean {
  const reducedMotion = usePrefersReducedMotion()
  const [shouldPlay] = useState(() => {
    if (typeof window === 'undefined') return false
    if (reducedMotion) return false
    return !window.sessionStorage.getItem(INTRO_PLAYED_KEY)
  })

  useEffect(() => {
    if (shouldPlay) window.sessionStorage.setItem(INTRO_PLAYED_KEY, '1')
  }, [shouldPlay])

  return shouldPlay
}

/** Full COURTSIDE lockup playing its one-shot entrance animation, centred over the page
 * background. Calls `onDone` ~1.6s after mount (the ~1.3s animation plus a short hold) or
 * immediately on click/keypress, then fades out over ~200ms before actually unmounting. */
export function BrandIntro({ onDone }: { onDone: () => void }) {
  const [leaving, setLeaving] = useState(false)

  useEffect(() => {
    if (leaving) return
    const timer = setTimeout(() => setLeaving(true), INTRO_HOLD_MS)
    return () => clearTimeout(timer)
  }, [leaving])

  useEffect(() => {
    if (!leaving) return
    const timer = setTimeout(onDone, FADE_OUT_MS)
    return () => clearTimeout(timer)
  }, [leaving, onDone])

  function skip() {
    setLeaving(true)
  }

  return (
    <div
      role="status"
      aria-label="Courtside is loading"
      onClick={skip}
      onKeyDown={skip}
      tabIndex={0}
      className={cn(
        'bg-paper fixed inset-0 z-50 flex cursor-pointer items-center justify-center outline-none transition-opacity duration-200',
        leaving ? 'opacity-0' : 'opacity-100'
      )}
    >
      <img
        src="/images/brand/courtside-logo-intro.svg"
        alt="Courtside"
        className="w-[min(80vw,420px)] object-contain"
      />
      <span className="sr-only">Loading…</span>
    </div>
  )
}
