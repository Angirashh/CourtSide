import { api } from './client'
import type {
  Court,
  CourtRescheduleResponse,
  EventFormat,
  RegistrationStatus,
  ScheduleRunAccepted,
  ScheduleRunStatusResponse,
  ScoringConfig,
  Tournament,
  TournamentCategory,
  TournamentDetail,
  TournamentFormat,
  TournamentType,
  TeamTieConfig,
  TournamentTeam,
} from '@/types/api'

export interface CreateTournamentPayload {
  name: string
  format: TournamentFormat
  tournament_type: TournamentType
  event_formats?: Partial<Record<'singles' | 'doubles', EventFormat>>
  team_config?: TeamTieConfig
  scoring?: ScoringConfig
  category: TournamentCategory
  match_duration_minutes: number
  rest_time_minutes: number
  shuttle_cost: number
  shuttle_matches_per_unit: number
  venue: string
  venue_link?: string
  tournament_date: string
  courts: { name: string; hourly_rate: number; available_from_minutes?: number }[]
}

export interface TournamentTeamPayload {
  name?: string
  captain_player_id?: string | null
  seed?: number | null
}

export interface GenerateSchedulePayload {
  start_time: string
  num_groups?: number
  num_swiss_rounds?: number
  matches_per_player?: number
}

export interface UpdateTournamentDetailsPayload {
  venue?: string
  venue_link?: string
  tournament_date?: string
  registration_status?: RegistrationStatus
  max_players?: number
}

export interface CourtPayload {
  name: string
  hourly_rate: number
  available_from_minutes?: number
}

export interface CourtUpdatePayload {
  name?: string
  hourly_rate?: number
  available_from_minutes?: number
}

export interface CourtReschedulePayload {
  new_start_time: string
}

export const tournamentsApi = {
  list: () => api.get<Tournament[]>('/tournaments').then((r) => r.data),

  get: (id: string) => api.get<TournamentDetail>(`/tournaments/${id}`).then((r) => r.data),

  create: (payload: CreateTournamentPayload) =>
    api.post<TournamentDetail>('/tournaments', payload).then((r) => r.data),

  addTeam: (tournamentId: string, name: string) =>
    api.post<TournamentTeam>('/tournaments/' + tournamentId + '/teams', { name }).then((r) => r.data),

  updateTeam: (tournamentId: string, teamId: string, payload: TournamentTeamPayload) =>
    api.patch<TournamentTeam>('/tournaments/' + tournamentId + '/teams/' + teamId, payload).then((r) => r.data),

  finalizeSeeding: (id: string) =>
    api.post(`/tournaments/${id}/finalize-seeding`).then((r) => r.data),

  updateDetails: (id: string, payload: UpdateTournamentDetailsPayload) =>
    api.patch<Tournament>(`/tournaments/${id}`, payload).then((r) => r.data),

  // Schedule generation runs in the background (docs/deployment_aws.md WI-2) -- this returns
  // a run id immediately; poll getScheduleRun for the outcome.
  generateSchedule: (id: string, payload: GenerateSchedulePayload) =>
    api
      .post<ScheduleRunAccepted>(`/tournaments/${id}/generate-schedule`, payload)
      .then((r) => r.data),

  getScheduleRun: (tournamentId: string, runId: string) =>
    api
      .get<ScheduleRunStatusResponse>(`/tournaments/${tournamentId}/schedule-runs/${runId}`)
      .then((r) => r.data),

  remove: (id: string) => api.delete(`/tournaments/${id}`).then((r) => r.data),

  start: (id: string) => api.post<Tournament>(`/tournaments/${id}/start`).then((r) => r.data),

  end: (id: string) => api.post<Tournament>(`/tournaments/${id}/end`).then((r) => r.data),

  addCourt: (id: string, payload: CourtPayload) =>
    api.post<Court>(`/tournaments/${id}/courts`, payload).then((r) => r.data),

  updateCourt: (id: string, courtId: string, payload: CourtUpdatePayload) =>
    api.patch<Court>(`/tournaments/${id}/courts/${courtId}`, payload).then((r) => r.data),

  removeCourt: (id: string, courtId: string) =>
    api.delete(`/tournaments/${id}/courts/${courtId}`).then((r) => r.data),

  rescheduleCourt: (id: string, courtId: string, payload: CourtReschedulePayload) =>
    api
      .patch<CourtRescheduleResponse>(`/tournaments/${id}/courts/${courtId}/reschedule`, payload)
      .then((r) => r.data),
}
