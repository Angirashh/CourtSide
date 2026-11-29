import { useEffect, useRef, useState } from 'react'
import { cn } from '@/lib/utils'

/** Looping jump-smash mark, used whenever no layout can be shown yet (route chunk downloading,
 * auth resolving, a redirect) or a long server-heavy action is in flight. Delays `delayMs`
 * before rendering anything, so a load that finishes before the delay elapses never flashes a
 * loader at all. For call sites that swap an entire region in and out based on this delay (not
 * just mount/unmount it directly), pair this with `useDelayedVisibility` below so the "stay
 * visible for `minVisibleMs`" guarantee survives the underlying condition flipping back to
 * false quickly. */
export function BrandLoader({
  size = 64,
  label = 'Loading…',
  delayMs = 300,
  className,
}: {
  size?: number
  label?: string
  delayMs?: number
  /** Kept for API symmetry with `useDelayedVisibility`; callers that mount/unmount `BrandLoader`
   * directly via a JSX condition can't make it outlive that unmount, so the minimum-visible
   * guarantee for those call sites belongs on the condition itself (see `useDelayedVisibility`). */
  minVisibleMs?: number
  className?: string
}) {
  const [visible, setVisible] = useState(delayMs <= 0)

  useEffect(() => {
    if (delayMs <= 0) return
    const timer = setTimeout(() => setVisible(true), delayMs)
    return () => clearTimeout(timer)
  }, [delayMs])

  if (!visible) return null

  return (
    <div role="status" aria-label={label} className={cn('flex flex-col items-center gap-3', className)}>
      <img
        src="/images/brand/courtside-mark-loader.svg"
        alt=""
        aria-hidden="true"
        className="shrink-0 object-contain"
        style={{ height: size, width: 'auto', aspectRatio: '1032 / 1080' }}
      />
      {label && <span className="text-sm text-cream-200/60">{label}</span>}
      <span className="sr-only">Loading…</span>
    </div>
  )
}

/** Centred full-page footprint, same size as the old `FullPageSpinner` -- drop-in for Suspense
 * fallbacks and other "nothing to show yet" waits. */
export function FullPageBrandLoader({ label }: { label?: string }) {
  return (
    <div className="flex h-[60svh] w-full items-center justify-center">
      <BrandLoader size={72} label={label} />
    </div>
  )
}

/** Delays a boolean's rise by `delayMs` and, once risen, holds it for at least `minVisibleMs`
 * before it's allowed to fall again -- the single place the "no flash on fast loads, no flicker
 * on fast finishes" rule lives. Use the returned value (not the raw `active` condition) to decide
 * when to swap a region for a `BrandLoader`, e.g. a dialog body while a mutation is pending. */
export function useDelayedVisibility(active: boolean, delayMs = 300, minVisibleMs = 500): boolean {
  const [visible, setVisible] = useState(false)
  const shownAtRef = useRef<number | null>(null)

  useEffect(() => {
    if (active) {
      const timer = setTimeout(() => {
        shownAtRef.current = Date.now()
        setVisible(true)
      }, delayMs)
      return () => clearTimeout(timer)
    }

    if (shownAtRef.current == null) {
      setVisible(false)
      return
    }
    const remaining = Math.max(0, minVisibleMs - (Date.now() - shownAtRef.current))
    const timer = setTimeout(() => {
      shownAtRef.current = null
      setVisible(false)
    }, remaining)
    return () => clearTimeout(timer)
  }, [active, delayMs, minVisibleMs])

  return visible
}
