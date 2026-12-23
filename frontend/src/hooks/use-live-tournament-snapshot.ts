import { useEffect } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  livePublicApi,
  type LiveTournamentDelta,
  type LiveTournamentSnapshot,
} from '@/lib/api/live-public'

export const liveSnapshotKeys = {
  detail: (tournamentId: string) => ['live-snapshot', tournamentId] as const,
}

// SSE is the primary path (sub-second -- architecture.md S:6.4's 500ms flush loop); this is
// just the reconnect/missed-event backstop, so it can be far shorter than the OLD system's
// 45s LIVE_PAGE_BACKSTOP_MS (use-public.ts, built for slow-changing standings) without
// over-polling -- a live point score is exactly the kind of fast-changing data a backstop
// interval should stay short for.
const LIVE_SNAPSHOT_BACKSTOP_MS = 10_000

function mergeDelta(
  current: LiveTournamentSnapshot | undefined,
  delta: LiveTournamentDelta
): LiveTournamentSnapshot | undefined {
  if (!current) return current
  const byId = new Map(current.matches.map((m) => [m.id, m]))
  for (const match of delta.matches) byId.set(match.id, match)
  return { ...current, version: delta.version, matches: Array.from(byId.values()) }
}

/** Phase 2.3.0: the spectator-facing counterpart to the operator tapper's `useLiveMatch` -- a
    backstop poll of `GET .../snapshot` combined with the real viewer SSE stream
    (`GET .../stream`), which (unlike the OLD `useLiveTournamentEvents` in `use-public.ts`, a
    bare wake-up ping that just triggers a REST refetch) carries the actual match data: a
    `snapshot` event replaces the cached value wholesale, a `delta` event merges in just the
    matches that changed. A dropped/reconnected connection self-heals for free, since the
    backend always sends a full `snapshot` as the first event on any new connection -- no
    gap-filling logic needed here beyond "replace wholesale on snapshot, merge on delta." */
export function useLiveTournamentSnapshot(tournamentId: string | undefined, enabled: boolean = true) {
  const queryClient = useQueryClient()
  const key = liveSnapshotKeys.detail(tournamentId ?? '')

  const query = useQuery({
    queryKey: key,
    queryFn: () => livePublicApi.getSnapshot(tournamentId!),
    enabled: !!tournamentId && enabled,
    refetchInterval: LIVE_SNAPSHOT_BACKSTOP_MS,
  })

  useEffect(() => {
    if (!tournamentId || !enabled) return
    const detailKey = liveSnapshotKeys.detail(tournamentId)
    const source = new EventSource(`/api/v1/live/tournaments/${tournamentId}/stream`)
    source.addEventListener('snapshot', (event: MessageEvent) => {
      queryClient.setQueryData<LiveTournamentSnapshot>(detailKey, JSON.parse(event.data))
    })
    source.addEventListener('delta', (event: MessageEvent) => {
      const delta = JSON.parse(event.data) as LiveTournamentDelta
      queryClient.setQueryData<LiveTournamentSnapshot | undefined>(detailKey, (current) => mergeDelta(current, delta))
    })
    return () => source.close()
  }, [tournamentId, enabled, queryClient])

  return query
}
