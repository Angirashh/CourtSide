import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Wifi, WifiOff } from 'lucide-react'
import { useOnlineStatus } from '@/hooks/use-online-status'
import { cn } from '@/lib/utils'

// Slim, non-blocking strip -- never a dialog/toast that could stack on top of other UI. Meant to
// be rendered right above a shell's fixed bottom nav (see app-shell/operator-shell/public-shell)
// inside the same fixed-to-viewport wrapper, so it never covers the nav and never needs its own
// safe-area padding -- the nav below it already reserves that space.
export function OfflineBanner({ className }: { className?: string }) {
  const online = useOnlineStatus()
  const queryClient = useQueryClient()
  const [justReconnected, setJustReconnected] = useState(false)
  const wasOffline = useRef(false)

  useEffect(() => {
    if (!online) {
      wasOffline.current = true
      return
    }
    if (!wasOffline.current) return
    wasOffline.current = false
    // Active queries paused while offline (see queryClient's networkMode: 'offlineFirst') are
    // stale the instant connectivity returns -- refetch them now rather than waiting for the
    // next poll interval or window focus.
    queryClient.refetchQueries({ type: 'active' })
    setJustReconnected(true)
    const timer = setTimeout(() => setJustReconnected(false), 2500)
    return () => clearTimeout(timer)
  }, [online, queryClient])

  if (online && !justReconnected) return null

  return (
    <div
      role="status"
      aria-live="polite"
      className={cn(
        'relative z-banner flex animate-fade-in items-center justify-center gap-2 border-t px-4 py-2 text-center text-xs font-semibold',
        online ? 'border-success/30 bg-success-bg text-success' : 'border-warning/30 bg-ink-card text-warning',
        className
      )}
    >
      {online ? (
        <>
          <Wifi className="size-3.5 shrink-0" aria-hidden="true" />
          Back online
        </>
      ) : (
        <>
          <WifiOff className="size-3.5 shrink-0" aria-hidden="true" />
          You&apos;re offline — scores and fixtures will update when you&apos;re back.
        </>
      )}
    </div>
  )
}
