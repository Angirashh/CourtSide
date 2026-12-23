import { api } from './client'
import type { LiveGame } from '@/types/api'

// Phase 2.3.0: the spectator-facing counterpart to `live-matches.ts` -- no auth (same as
// every other `public*` endpoint), and a different response shape than the operator API's
// `LiveMatchState`: the backend's `to_delta_dict()` (unlike `to_operator_dict()`) excludes
// `seq`, which is operator-only bookkeeping a viewer never needs.

export interface LiveViewerMatch {
  id: string
  status: string
  court: string | null
  game_no: number
  s1: number
  s2: number
  games: LiveGame[]
  side1: string
  side2: string
}

export interface LiveTournamentSnapshot {
  type: 'snapshot'
  version: number
  matches: LiveViewerMatch[]
  courts: { id: string; name: string }[]
  // Live, partial-tournament standings -- always empty today, see this field's own
  // backend-side docstring (`_build_snapshot` in `app/live/routes.py`); not yet built.
  standings: unknown[]
  // Static per-tournament setting (`Tournament.scoring.best_of`), not per-match state -- only
  // on the snapshot, never on a delta, since it can't change mid-tournament.
  best_of: number
}

export interface LiveTournamentDelta {
  type: 'delta'
  version: number
  matches: LiveViewerMatch[]
}

export const livePublicApi = {
  getSnapshot: (tournamentId: string) =>
    api.get<LiveTournamentSnapshot>(`/live/tournaments/${tournamentId}/snapshot`).then((r) => r.data),
}
