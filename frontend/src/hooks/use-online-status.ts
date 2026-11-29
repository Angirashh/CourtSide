import { useEffect, useState } from 'react'

/** Tracks the browser's online/offline state live (navigator.onLine plus the window events) --
    mirrors use-reduced-motion's shape. `navigator.onLine` only reflects link-layer connectivity
    (e.g. still true on a captive Wi-Fi with no real internet), so this is a best-effort signal,
    not a guarantee requests will succeed -- query retries/errors are still the source of truth
    for that. */
export function useOnlineStatus(): boolean {
  const [online, setOnline] = useState(() => typeof navigator === 'undefined' || navigator.onLine)

  useEffect(() => {
    const goOnline = () => setOnline(true)
    const goOffline = () => setOnline(false)
    window.addEventListener('online', goOnline)
    window.addEventListener('offline', goOffline)
    return () => {
      window.removeEventListener('online', goOnline)
      window.removeEventListener('offline', goOffline)
    }
  }, [])

  return online
}
