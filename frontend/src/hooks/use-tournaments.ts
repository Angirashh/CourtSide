import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  tournamentsApi,
  type CourtPayload,
  type CourtReschedulePayload,
  type CourtUpdatePayload,
  type CreateTournamentPayload,
  type GenerateSchedulePayload,
  type UpdateTournamentDetailsPayload,
  type TournamentTeamPayload,
} from '@/lib/api/tournaments'
import type { ScheduleRunStatus } from '@/types/api'

export const tournamentKeys = {
  all: ['tournaments'] as const,
  detail: (id: string) => ['tournaments', id] as const,
  scheduleRun: (tournamentId: string, runId: string) => ['tournaments', tournamentId, 'schedule-runs', runId] as const,
}

const SCHEDULE_RUN_POLL_MS = 2_000

const TERMINAL_SCHEDULE_RUN_STATUSES: ScheduleRunStatus[] = ['APPLIED', 'FAILED', 'SUPERSEDED']

export function useTournaments() {
  return useQuery({
    queryKey: tournamentKeys.all,
    queryFn: tournamentsApi.list,
  })
}

export function useTournament(id: string | undefined, options: { refetchInterval?: number } = {}) {
  return useQuery({
    queryKey: tournamentKeys.detail(id ?? ''),
    queryFn: () => tournamentsApi.get(id!),
    enabled: !!id,
    refetchInterval: options.refetchInterval,
  })
}

export function useCreateTournament() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (payload: CreateTournamentPayload) => tournamentsApi.create(payload),
    onSuccess: () => qc.invalidateQueries({ queryKey: tournamentKeys.all }),
  })
}

export function useAddTournamentTeam(tournamentId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (name: string) => tournamentsApi.addTeam(tournamentId, name),
    onSuccess: () => qc.invalidateQueries({ queryKey: tournamentKeys.detail(tournamentId) }),
  })
}

export function useUpdateTournamentTeam(tournamentId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ teamId, payload }: { teamId: string; payload: TournamentTeamPayload }) =>
      tournamentsApi.updateTeam(tournamentId, teamId, payload),
    onSuccess: () => qc.invalidateQueries({ queryKey: tournamentKeys.detail(tournamentId) }),
  })
}

export function useFinalizeSeeding(tournamentId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => tournamentsApi.finalizeSeeding(tournamentId),
    onSuccess: () => qc.invalidateQueries({ queryKey: tournamentKeys.detail(tournamentId) }),
  })
}

export function useUpdateTournamentDetails(tournamentId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (payload: UpdateTournamentDetailsPayload) => tournamentsApi.updateDetails(tournamentId, payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: tournamentKeys.detail(tournamentId) })
      qc.invalidateQueries({ queryKey: tournamentKeys.all })
    },
  })
}

export function useGenerateSchedule(tournamentId: string) {
  // No onSuccess invalidation here -- generating no longer means "done": it means "queued".
  // useScheduleRun's own polling invalidates the tournament detail once the run actually
  // reaches APPLIED (docs/deployment_aws.md WI-2).
  return useMutation({
    mutationFn: (payload: GenerateSchedulePayload) => tournamentsApi.generateSchedule(tournamentId, payload),
  })
}

export function useScheduleRun(tournamentId: string, runId: string | undefined) {
  const qc = useQueryClient()
  return useQuery({
    queryKey: tournamentKeys.scheduleRun(tournamentId, runId ?? ''),
    queryFn: async () => {
      const run = await tournamentsApi.getScheduleRun(tournamentId, runId!)
      if (TERMINAL_SCHEDULE_RUN_STATUSES.includes(run.status)) {
        qc.invalidateQueries({ queryKey: tournamentKeys.detail(tournamentId) })
      }
      return run
    },
    enabled: !!runId,
    refetchInterval: (query) => (query.state.data && TERMINAL_SCHEDULE_RUN_STATUSES.includes(query.state.data.status) ? false : SCHEDULE_RUN_POLL_MS),
  })
}

export function useDeleteTournament(tournamentId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => tournamentsApi.remove(tournamentId),
    onSuccess: () => {
      qc.removeQueries({ queryKey: tournamentKeys.detail(tournamentId) })
      qc.invalidateQueries({ queryKey: tournamentKeys.all })
    },
  })
}

export function useStartTournament(tournamentId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => tournamentsApi.start(tournamentId),
    onSuccess: () => qc.invalidateQueries({ queryKey: tournamentKeys.detail(tournamentId) }),
  })
}

export function useEndTournament(tournamentId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => tournamentsApi.end(tournamentId),
    onSuccess: () => qc.invalidateQueries({ queryKey: tournamentKeys.detail(tournamentId) }),
  })
}

export function useAddCourt(tournamentId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (payload: CourtPayload) => tournamentsApi.addCourt(tournamentId, payload),
    onSuccess: () => qc.invalidateQueries({ queryKey: tournamentKeys.detail(tournamentId) }),
  })
}

export function useUpdateCourt(tournamentId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ courtId, payload }: { courtId: string; payload: CourtUpdatePayload }) =>
      tournamentsApi.updateCourt(tournamentId, courtId, payload),
    onSuccess: () => qc.invalidateQueries({ queryKey: tournamentKeys.detail(tournamentId) }),
  })
}

export function useRemoveCourt(tournamentId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (courtId: string) => tournamentsApi.removeCourt(tournamentId, courtId),
    onSuccess: () => qc.invalidateQueries({ queryKey: tournamentKeys.detail(tournamentId) }),
  })
}

export function useRescheduleCourt(tournamentId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ courtId, payload }: { courtId: string; payload: CourtReschedulePayload }) =>
      tournamentsApi.rescheduleCourt(tournamentId, courtId, payload),
    onSuccess: () => qc.invalidateQueries({ queryKey: tournamentKeys.detail(tournamentId) }),
  })
}
