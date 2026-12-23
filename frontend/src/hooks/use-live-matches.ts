import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  liveMatchesApi,
  type GameCompletePayload,
  type StartLiveMatchPayload,
  type WalkoverPayload,
} from '@/lib/api/live-matches'
import { tournamentKeys } from './use-tournaments'

export const liveMatchKeys = {
  all: ['live-matches'] as const,
  detail: (matchId: string) => ['live-matches', matchId] as const,
}

// No optimistic update / outbox wiring here -- these three (GET + two one-shot durable
// actions) fit the existing useMutation + invalidate-on-success pattern perfectly fine as-is.
// The score-tap mutation and games/{n}/complete deliberately aren't here: they need the
// dedicated optimistic/outbox-aware hook design (Phase 2.2.3), not yet built -- adding a
// naive useMutation for them now would just be thrown away once that hook replaces it.

export function useLiveMatch(matchId: string | undefined) {
  return useQuery({
    queryKey: liveMatchKeys.detail(matchId ?? ''),
    queryFn: () => liveMatchesApi.get(matchId!),
    enabled: !!matchId,
  })
}

function invalidateLiveMatch(qc: ReturnType<typeof useQueryClient>, tournamentId: string, matchId: string) {
  qc.invalidateQueries({ queryKey: liveMatchKeys.detail(matchId) })
  // The old one-shot matches list reads the same underlying LiveMatch row, so it needs to
  // reflect a live-started/walked-over/no-result match immediately too, not just after its
  // next poll -- both UIs read the same data during the Phase 2.2 transition.
  qc.invalidateQueries({ queryKey: ['matches', tournamentId] })
  qc.invalidateQueries({ queryKey: tournamentKeys.detail(tournamentId) })
}

export function useStartLiveMatch(tournamentId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ matchId, payload }: { matchId: string; payload?: StartLiveMatchPayload }) =>
      liveMatchesApi.start(matchId, payload),
    onSuccess: (_data, { matchId }) => invalidateLiveMatch(qc, tournamentId, matchId),
  })
}

// A plain one-shot useMutation, same shape as the other durable actions below -- unlike the
// per-tap score update, this fires at most once per game (behind a confirm dialog, Phase
// 2.2.4), so it doesn't need the tapper hook's optimistic/outbox machinery. It does share
// that endpoint's accept/reject-by-seq response envelope (`ScoreUpdateResponse`), though, so
// the caller still has to check `.accepted` -- a stale `seq` here isn't an error, just a
// signal that something else updated the match a moment earlier.
export function useCompleteLiveMatchGame(tournamentId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ matchId, gameNo, payload }: { matchId: string; gameNo: number; payload: GameCompletePayload }) =>
      liveMatchesApi.completeGame(matchId, gameNo, payload),
    onSuccess: (_data, { matchId }) => invalidateLiveMatch(qc, tournamentId, matchId),
  })
}

export function useWalkoverLiveMatch(tournamentId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ matchId, payload }: { matchId: string; payload: WalkoverPayload }) =>
      liveMatchesApi.walkover(matchId, payload),
    onSuccess: (_data, { matchId }) => invalidateLiveMatch(qc, tournamentId, matchId),
  })
}

export function useNoResultLiveMatch(tournamentId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (matchId: string) => liveMatchesApi.noResult(matchId),
    onSuccess: (_data, matchId) => invalidateLiveMatch(qc, tournamentId, matchId),
  })
}
