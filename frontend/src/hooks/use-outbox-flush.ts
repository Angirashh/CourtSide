import { useEffect, useRef } from 'react'
import { useQueryClient, type QueryClient } from '@tanstack/react-query'
import { liveMatchesApi } from '@/lib/api/live-matches'
import { clearPending, getPending, listPendingMatchIds } from '@/lib/live-outbox'
import { useOnlineStatus } from './use-online-status'
import { liveMatchKeys } from './use-live-matches'

// Phase 2.2.1: the outbox's reconnect/resend side -- architecture.md S:6.3: "Outbox in
// IndexedDB keyed by match_id... resend on reconnect/visibility change." 2.2.0 only built
// the storage (`live-outbox.ts`); this is what actually drains it.

async function flushPendingMatch(matchId: string): Promise<void> {
  const payload = await getPending(matchId)
  if (!payload) return
  try {
    await liveMatchesApi.updateScore(matchId, payload)
    // Whether the server accepted it or rejected it as stale (a newer seq already arrived
    // some other way), resending the same payload again later wouldn't do anything useful
    // either way -- safe to drop in both cases.
    await clearPending(matchId)
  } catch {
    // Still offline, or a genuine server error -- leave it queued for the next
    // reconnect/visibility trigger rather than losing it.
  }
}

/** Resends every match's queued payload, if any. Exported on its own (not just used inside
    `useOutboxFlush` below) so a caller can also trigger it directly -- e.g. right after an
    online `PUT /score` call itself fails, without waiting for the next reconnect/visibility
    event. */
export async function flushOutbox(queryClient: QueryClient): Promise<void> {
  const matchIds = await listPendingMatchIds()
  if (matchIds.length === 0) return
  await Promise.all(matchIds.map(flushPendingMatch))
  queryClient.invalidateQueries({ queryKey: liveMatchKeys.all })
}

/** Mounted once per tapper session (Phase 2.2.3) -- resends any match's queued outbox entry
    on reconnect or when the tab becomes visible again, plus once on mount in case anything
    was left queued from a previous session that closed or crashed before it could resend. */
export function useOutboxFlush(): void {
  const queryClient = useQueryClient()
  const online = useOnlineStatus()
  const wasOnline = useRef(online)

  // Mount: catch anything still queued from a previous session.
  useEffect(() => {
    flushOutbox(queryClient)
  }, [queryClient])

  // Reconnect: only on a genuine offline -> online transition, not every render where
  // `online` happens to already be true.
  useEffect(() => {
    if (online && !wasOnline.current) {
      flushOutbox(queryClient)
    }
    wasOnline.current = online
  }, [online, queryClient])

  // Visibility change: the operator's tab/device coming back to the foreground, which on
  // mobile often coincides with a connection that was asleep rather than a tracked "offline".
  useEffect(() => {
    const handleVisibility = () => {
      if (document.visibilityState === 'visible') flushOutbox(queryClient)
    }
    document.addEventListener('visibilitychange', handleVisibility)
    return () => document.removeEventListener('visibilitychange', handleVisibility)
  }, [queryClient])
}
