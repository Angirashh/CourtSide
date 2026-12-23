import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { matchesApi, type MatchFilters } from '@/lib/api/matches'
import { tournamentKeys } from './use-tournaments'
import { liveMatchKeys } from './use-live-matches'

export function useMatches(tournamentId: string | undefined, filters: MatchFilters = {}) {
  return useQuery({
    queryKey: ['matches', tournamentId, filters],
    queryFn: () => matchesApi.list(tournamentId!, filters),
    enabled: !!tournamentId,
  })
}

// Every mutation below writes the same underlying LiveMatch row that the newer live-scoring
// page reads through its own `liveMatchKeys.detail` query (see use-live-matches.ts's own
// `invalidateLiveMatch` for the same pairing) -- without invalidating it here too, that page
// keeps showing the pre-mutation state (e.g. "not started") until its 15s staleTime lapses.
function invalidateMatch(qc: ReturnType<typeof useQueryClient>, tournamentId: string, matchId: string) {
  qc.invalidateQueries({ queryKey: ['matches', tournamentId] })
  qc.invalidateQueries({ queryKey: tournamentKeys.detail(tournamentId) })
  qc.invalidateQueries({ queryKey: liveMatchKeys.detail(matchId) })
}

export function useStartMatch(tournamentId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (matchId: string) => matchesApi.start(matchId),
    onSuccess: (_data, matchId) => invalidateMatch(qc, tournamentId, matchId),
  })
}

export function useMarkNoResult(tournamentId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (matchId: string) => matchesApi.markNoResult(matchId),
    onSuccess: (_data, matchId) => invalidateMatch(qc, tournamentId, matchId),
  })
}

export function useSubmitScore(tournamentId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({
      matchId,
      winnerId,
      scores,
    }: {
      matchId: string
      winnerId: string
      scores: { p1: number; p2: number }[]
    }) => matchesApi.submitScore(matchId, { winner_id: winnerId, scores }),
    onSuccess: (_data, { matchId }) => invalidateMatch(qc, tournamentId, matchId),
  })
}

export function useCorrectScore(tournamentId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({
      matchId,
      winnerId,
      scores,
    }: {
      matchId: string
      winnerId: string
      scores: { p1: number; p2: number }[]
    }) => matchesApi.correctScore(matchId, { winner_id: winnerId, scores }),
    onSuccess: (_data, { matchId }) => invalidateMatch(qc, tournamentId, matchId),
  })
}
