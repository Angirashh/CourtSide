import { api } from './client'
import type { LiveMatchState } from '@/types/api'

export interface StartLiveMatchPayload {
  court_id?: string
}

export interface ScoreUpdatePayload {
  seq: number
  game_no: number
  s1: number
  s2: number
}

export interface GameCompletePayload {
  seq: number
  s1: number
  s2: number
}

export interface WalkoverPayload {
  winner_side: 1 | 2
  reason?: string
}

// `PUT .../score` and `POST .../games/{n}/complete` share this response shape
// (architecture.md S:6.2): a stale/duplicate `seq` comes back as `accepted: false` rather
// than an error, so the caller can tell "ignored, here's the real current state" apart from
// a genuine validation failure (422, thrown as an axios error instead).
export interface ScoreUpdateResponse {
  accepted: boolean
  seq: number | null
  reason: string | null
  current_seq: number | null
  state: LiveMatchState | null
}

export const liveMatchesApi = {
  get: (matchId: string) => api.get<LiveMatchState>(`/live/matches/${matchId}`).then((r) => r.data),

  start: (matchId: string, payload: StartLiveMatchPayload = {}) =>
    api.post<LiveMatchState>(`/live/matches/${matchId}/start`, payload).then((r) => r.data),

  updateScore: (matchId: string, payload: ScoreUpdatePayload) =>
    api.put<ScoreUpdateResponse>(`/live/matches/${matchId}/score`, payload).then((r) => r.data),

  completeGame: (matchId: string, gameNo: number, payload: GameCompletePayload) =>
    api
      .post<ScoreUpdateResponse>(`/live/matches/${matchId}/games/${gameNo}/complete`, payload)
      .then((r) => r.data),

  walkover: (matchId: string, payload: WalkoverPayload) =>
    api.post<LiveMatchState>(`/live/matches/${matchId}/walkover`, payload).then((r) => r.data),

  noResult: (matchId: string) =>
    api.post<LiveMatchState>(`/live/matches/${matchId}/no-result`).then((r) => r.data),
}
