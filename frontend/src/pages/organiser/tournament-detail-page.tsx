import { useState } from 'react'
import axios from 'axios'
import { Link, useParams } from 'react-router-dom'
import { ArrowLeft, Check, Copy, Play, Trophy } from 'lucide-react'
import { useTournament } from '@/hooks/use-tournaments'
import { useUrlParam } from '@/hooks/use-url-param'
import { EmptyState } from '@/components/ui/empty-state'
import { ErrorState } from '@/components/ui/error-state'
import { Skeleton, SkeletonCard } from '@/components/ui/skeleton'
import { RegistrationStatusBadge, TournamentStatusBadge } from '@/components/ui/status-badge'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { RosterTab } from '@/components/tournament/roster-tab'
import { OperatorsTab } from '@/components/tournament/operators-tab'
import { CoOrganisersTab } from '@/components/tournament/co-organisers-tab'
import { EditTournamentDetailsDialog } from '@/components/tournament/edit-tournament-details-dialog'
import { EditCourtsDialog } from '@/components/tournament/edit-courts-dialog'
import { ScheduleDialog } from '@/components/tournament/schedule-dialog'
import { TournamentLifecycleActions } from '@/components/tournament/tournament-lifecycle-actions'
import { ScheduleSummaryTab } from '@/components/tournament/schedule-summary-tab'
import { StatsTab } from '@/components/tournament/stats-tab'
import { DeleteTournamentDialog } from '@/components/tournament/delete-tournament-dialog'
import { CourtBookingsSection } from '@/components/tournament/court-bookings-section'
import { FixtureVisualizer } from '@/components/fixtures/fixture-visualizer'
import { StandingsView } from '@/components/fixtures/standings-view'
import { TeamFixtureVisualizer } from '@/components/fixtures/team-fixture-visualizer'
import { TeamStandingsView } from '@/components/fixtures/team-standings-view'
import { useLockTeamTie, useUnlockTeamTie } from '@/hooks/use-team-ties'
import { toast } from 'sonner'
import { extractErrorMessage } from '@/lib/api/client'
import { formatLabel, formatPlainDate } from '@/lib/utils'

function TournamentDetailSkeleton() {
  return (
    <div className="space-y-6">
      <Skeleton className="h-4 w-28" />
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="space-y-2">
          <div className="flex items-center gap-2">
            <Skeleton className="h-7 w-56" />
            <Skeleton className="h-5 w-16 rounded-full" />
          </div>
          <Skeleton className="h-4 w-72" />
        </div>
        <Skeleton className="h-10 w-32 rounded-xl" />
      </div>
      <div className="flex gap-2 overflow-x-auto">
        {Array.from({ length: 7 }).map((_, i) => (
          <Skeleton key={i} className="h-8 w-24 shrink-0 rounded-xl" />
        ))}
      </div>
      <SkeletonCard className="space-y-4">
        <Skeleton className="h-5 w-40" />
        <Skeleton className="h-32 w-full" />
        <Skeleton className="h-32 w-full" />
      </SkeletonCard>
    </div>
  )
}

export function TournamentDetailPage() {
  const { id } = useParams<{ id: string }>()
  const { data: tournament, isLoading, isError, error, refetch } = useTournament(id)
  const lockTie = useLockTeamTie(id ?? '')
  const unlockTie = useUnlockTeamTie(id ?? '')
  const [activeTab, setActiveTab] = useUrlParam('tab', 'fixtures')

  if (isLoading) return <TournamentDetailSkeleton />
  if (isError && !tournament && !(axios.isAxiosError(error) && error.response?.status === 404)) {
    return <ErrorState description="Check your connection and try again." onRetry={() => refetch()} />
  }
  if (!tournament) {
    return <EmptyState icon={Trophy} title="Tournament not found" description="It may have been removed, or you don't have access to it." />
  }

  const realPlayers = tournament.players.filter((p) => !p.is_placeholder)
  // `event_formats` is also populated for a single chosen event (e.g. { singles: ... }) -- only a
  // genuinely combined singles+doubles tournament is unsupported by this page's schedule/operate flow.
  const setupOnly = Object.keys(tournament.event_formats ?? {}).length > 1
  const isTeamTournament = tournament.tournament_type === 'TEAM'
  const participantCount = isTeamTournament ? tournament.teams.length : realPlayers.length
  const teamGames = tournament.team_ties.flatMap((tie) => tie.games)

  return (
    <div className="space-y-6">
      <Link to="/organiser" className="inline-flex items-center gap-1.5 text-sm font-semibold text-court-cream/60 underline hover:text-court-cream/85">
        <ArrowLeft className="size-4" />
        All tournaments
      </Link>

      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
            <h1 className="min-w-0 break-words font-display text-2xl tracking-tight text-court-cream sm:text-3xl">{tournament.name}</h1>
            <TournamentStatusBadge status={tournament.status} />
            <RegistrationStatusBadge status={tournament.registration_status} />
          </div>
          <p className="mt-1 flex flex-wrap items-center gap-x-1 text-sm font-medium text-court-cream/60">
            <span>
              {tournament.tournament_type === 'TEAM' ? 'Team' : 'Individual'} · {' '}
              {tournament.event_formats
                ? Object.entries(tournament.event_formats).map(([event, eventFormat]) => `${event[0].toUpperCase()}${event.slice(1)} (${formatLabel(eventFormat)})`).join(' + ')
                : formatLabel(tournament.format)}
              {tournament.venue && <> · {tournament.venue}</>}
              {tournament.tournament_date && <> · {formatPlainDate(tournament.tournament_date)}</>}
            </span>
            <EditTournamentDetailsDialog
              tournamentId={tournament.id}
              venue={tournament.venue}
              venueLink={tournament.venue_link}
              tournamentDate={tournament.tournament_date}
              registrationStatus={tournament.registration_status}
              maxPlayers={tournament.max_players}
            />
            <EditCourtsDialog tournamentId={tournament.id} courts={tournament.courts} matches={tournament.matches} teamGames={teamGames} />
            <span>
              · ID <CopyTournamentId id={tournament.id} />
            </span>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          {!setupOnly && <Link to={`/organiser/${tournament.id}/operate`} className="inline-flex h-11 items-center gap-2 rounded-lg bg-ember-500 px-4 text-sm font-bold text-navy-950 shadow-sm transition-colors hover:bg-ember-400">
            <Play className="size-4" />
            Operate tournament
          </Link>}
          {!setupOnly && (tournament.status === 'DRAFT' || tournament.status === 'SCHEDULING') && participantCount >= 2 && (
            <ScheduleDialog
              tournamentId={tournament.id}
              format={tournament.format}
              tournamentDate={tournament.tournament_date}
              playerCount={participantCount}
              participantLabel={isTeamTournament ? 'teams' : 'players'}
              isRegenerate={tournament.status === 'SCHEDULING'}
            />
          )}
          {!setupOnly && <TournamentLifecycleActions tournamentId={tournament.id} status={tournament.status} />}
          <DeleteTournamentDialog tournamentId={tournament.id} name={tournament.name} status={tournament.status} />
        </div>
      </div>

      {tournament.schedule_summary && (
        <CourtBookingsSection
          tournamentId={tournament.id}
          tournamentStatus={tournament.status}
          courts={tournament.courts}
          matches={tournament.matches}
          teamGames={teamGames}
          bookings={tournament.schedule_summary.court_bookings}
        />
      )}

      <Tabs value={activeTab} onValueChange={setActiveTab}>
        <TabsList>
          <TabsTrigger value="fixtures">Fixtures</TabsTrigger>
          <TabsTrigger value="standings">Standings</TabsTrigger>
          <TabsTrigger value="schedule">Schedule</TabsTrigger>
          <TabsTrigger value="stats">Stats</TabsTrigger>
          <TabsTrigger value="roster">Roster</TabsTrigger>
          <TabsTrigger value="operators">Operators</TabsTrigger>
          <TabsTrigger value="co-organisers">Co-organisers</TabsTrigger>
        </TabsList>

        <TabsContent value="fixtures">
          {isTeamTournament ? (
            <TeamFixtureVisualizer
              ties={tournament.team_ties}
              teams={tournament.teams}
              players={tournament.players}
              courts={tournament.courts}
              canLock={tournament.status === 'SCHEDULING' || tournament.status === 'IN_PROGRESS'}
              busyId={lockTie.variables ?? unlockTie.variables}
              onUnlock={(tie) => unlockTie.mutate(tie.id, {
                onSuccess: () => toast.success('Lineup submission reopened.'),
                onError: (err) => toast.error(extractErrorMessage(err)),
              })}
              onLock={(tie) => lockTie.mutate(tie.id, {
                onSuccess: () => toast.success('Tie lineups locked.'),
                onError: (err) => toast.error(extractErrorMessage(err)),
              })}
            />
          ) : <FixtureVisualizer format={tournament.format} matches={tournament.matches} players={tournament.players} courts={tournament.courts} />}
        </TabsContent>

        <TabsContent value="standings">
          {isTeamTournament
            ? <TeamStandingsView tournamentId={tournament.id} format={tournament.format} />
            : <StandingsView format={tournament.format} matches={tournament.matches} players={tournament.players} />}
        </TabsContent>

        <TabsContent value="schedule">
          <ScheduleSummaryTab tournament={tournament} />
        </TabsContent>

        <TabsContent value="stats">
          <StatsTab tournament={tournament} />
        </TabsContent>

        <TabsContent value="roster">
          <RosterTab
            tournamentId={tournament.id}
            status={tournament.status}
            format={tournament.format}
            tournamentType={tournament.tournament_type}
            players={tournament.players}
            teams={tournament.teams}
            teamConfig={tournament.team_config}
          />
        </TabsContent>

        <TabsContent value="operators">
          <OperatorsTab tournamentId={tournament.id} />
        </TabsContent>

        <TabsContent value="co-organisers">
          <CoOrganisersTab tournamentId={tournament.id} />
        </TabsContent>
      </Tabs>
    </div>
  )
}

function CopyTournamentId({ id }: { id: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <button
      onClick={() => {
        navigator.clipboard.writeText(id)
        setCopied(true)
        setTimeout(() => setCopied(false), 1500)
      }}
      className="inline-flex items-center gap-1 rounded px-1 py-0.5 font-mono text-xs text-court-cream/60 transition-colors hover:bg-white/10 hover:text-court-cream"
      title="Copy tournament ID"
      aria-label="Copy tournament ID"
    >
      {id}
      {copied ? <Check className="size-3 text-success" /> : <Copy className="size-3 opacity-60" />}
    </button>
  )
}
