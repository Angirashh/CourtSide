import type { ScoringConfig } from '@/types/api'

// Phase 2.2.4: a client-side mirror of `backend/app/live/routes.py::_validate_game_score`,
// so an operator sees why "End game" is disabled (not yet enough points, no lead) instead of
// tapping it and getting a 422 back. Deliberately kept in exact lockstep with the backend's
// own checks and messages -- the backend is still the actual source of truth and re-validates
// this on `POST .../games/{n}/complete`; this is a UX pre-check, not a second authority.

export type GameScoreValidation = { ok: true; winner: 1 | 2 } | { ok: false; reason: string }

export function validateGameScore(s1: number, s2: number, scoring: ScoringConfig): GameScoreValidation {
  const { points_to_win: pointsToWin, win_by: winBy, cap } = scoring

  if (s1 > cap || s2 > cap) {
    return { ok: false, reason: `A game's score cannot exceed the cap (${cap}).` }
  }
  if (s1 === s2) {
    return { ok: false, reason: "A completed game can't end in a tie." }
  }

  const winner: 1 | 2 = s1 > s2 ? 1 : 2
  const winnerScore = Math.max(s1, s2)
  const loserScore = Math.min(s1, s2)

  if (winnerScore < pointsToWin) {
    return { ok: false, reason: `Neither side has reached ${pointsToWin} points yet.` }
  }
  if (winnerScore < cap && winnerScore - loserScore < winBy) {
    return {
      ok: false,
      reason: `The winner must lead by at least ${winBy} points, unless the game reaches the ${cap}-point cap.`,
    }
  }
  return { ok: true, winner }
}
