import { useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'
import { ArrowLeft, ArrowRight, CalendarDays, CheckCircle2, GitBranch, MapPin, Network, Repeat, Swords, Trophy, UserX, Users } from 'lucide-react'
import axios from 'axios'
import { useLiveTournamentEvents, usePublicStandings, usePublicTournament } from '@/hooks/use-public'
import { useLiveTournamentSnapshot } from '@/hooks/use-live-tournament-snapshot'
import { useCourtChangeAlerts } from '@/hooks/use-court-change-alerts'
import { useMyRegistrations } from '@/hooks/use-player-auth'
import { useOnlineStatus } from '@/hooks/use-online-status'
import { useSelfRegister } from '@/hooks/use-players'
import { useAuthStore } from '@/stores/auth-store'
import { Skeleton, SkeletonCard } from '@/components/ui/skeleton'
import { EmptyState } from '@/components/ui/empty-state'
import { ErrorState } from '@/components/ui/error-state'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Card } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Countdown, COUNTDOWN_WINDOW_MS } from '@/components/ui/countdown'
import { InfoPill } from '@/components/ui/info-pill'
import { RegistrationStatusBadge, TournamentStatusBadge } from '@/components/ui/status-badge'
import { FixtureVisualizer } from '@/components/fixtures/fixture-visualizer'
import { MyMatchesList } from '@/components/public/my-matches-list'
import { GroupStandingsTable } from '@/components/fixtures/group-standings-table'
import { TeamStandingsCard, leadingTeam } from '@/components/fixtures/team-standings-card'
import { TeamFixtureVisualizer } from '@/components/fixtures/team-fixture-visualizer'
import { TeamStandingsView } from '@/components/fixtures/team-standings-view'
import { CaptainLineupPanel } from '@/components/tournament/captain-lineup-panel'
import { PublicStandingsTable } from '@/components/public/public-standings-table'
import { MedalPodium } from '@/components/public/medal-podium'
import { LiveMatchCard } from '@/components/public/live-match-card'
// Hidden for now — didn't look good. import { MatchProgressBar } from '@/components/public/match-progress-bar'
import { extractErrorMessage } from '@/lib/api/client'
import { computeStandings, computeTeamStandings } from '@/lib/standings'
import type { StandingRow, TeamStandingRow } from '@/lib/standings'
import { formatMeta } from '@/lib/tournament-format'
import { categoryMeta } from '@/lib/tournament-category'
import { cn, countdownTarget, finalPodium, formatPlainDate, playerLabel } from '@/lib/utils'
import type { Player, PublicTournamentDetail, TournamentFormat } from '@/types/api'

const TAB_VALUES = ['overview', 'fixtures', 'standings', 'mine'] as const
type TabValue = (typeof TAB_VALUES)[number]

// ROUND_ROBIN and TEAM_FRIENDLY never set event_formats/team_config (they're always
// 1v1 singles play), so they fall through to the 'Singles' default below.
function disciplineLabel(tournament: PublicTournamentDetail, isTeamTournament: boolean): string {
  if (isTeamTournament) {
    const order = tournament.team_config?.match_order ?? []
    const labels: string[] = []
    if (order.includes('SINGLES')) labels.push('Singles')
    if (order.includes('DOUBLES')) labels.push('Doubles')
    if (order.includes('MIXED_DOUBLES')) labels.push('Mixed doubles')
    return labels.join(' & ') || 'Singles'
  }
  const events = tournament.event_formats
  if (events) {
    const labels: string[] = []
    if (events.singles) labels.push('Singles')
    if (events.doubles) labels.push('Doubles')
    if (labels.length) return labels.join(' & ')
  }
  return 'Singles'
}

function TournamentLiveSkeleton() {
  return (
    <div className="space-y-3">
      <section className="bg-tournament-hero -mx-4 -mt-7 px-4 pb-6 pt-4 sm:-mx-6 sm:px-6 lg:-mx-10 lg:-mt-9 lg:px-10 lg:pb-8 lg:pt-6">
        <div className="mx-auto max-w-[680px]">
          <div className="flex items-center justify-between">
            <Skeleton className="h-4 w-28" />
            <Skeleton className="h-6 w-28 rounded-full" />
          </div>
          <Skeleton className="mt-2.5 h-9 w-2/3 max-w-[380px]" />
          <Skeleton className="mt-2 h-4 w-56" />
          <div className="mt-4 grid grid-cols-2 gap-x-3 gap-y-5 rounded-2xl border border-white/10 bg-white/[0.06] p-5 sm:flex sm:flex-wrap sm:gap-3">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-10 w-full sm:w-32" />
            ))}
          </div>
        </div>
      </section>
      <div className="mx-auto max-w-[680px] space-y-5">
        <div className="flex gap-1">
          {Array.from({ length: 3 }).map((_, i) => (
            <Skeleton key={i} className="h-9 flex-1 rounded-full" />
          ))}
        </div>
        <SkeletonCard className="space-y-4">
          <Skeleton className="h-5 w-32" />
          <Skeleton className="h-28 w-full" />
          <Skeleton className="h-28 w-full" />
        </SkeletonCard>
      </div>
    </div>
  )
}

export function TournamentLivePage() {
  const { id } = useParams<{ id: string }>()
  const { data: tournament, isLoading, isError, error, refetch } = usePublicTournament(id)
  const { data: standings, isLoading: standingsLoading, isError: standingsError, refetch: refetchStandings } = usePublicStandings(id)
  // Skip (or drop) the SSE connection once the tournament is COMPLETED -- nothing can change it
  // further, so there's nothing left to push. Defaults to connected while status is still
  // unknown (tournament not loaded yet) so live/upcoming tournaments connect immediately.
  useLiveTournamentEvents(id, tournament?.status !== 'COMPLETED')
  // Same "skip once COMPLETED" condition as the SSE hook above -- a finished tournament can't
  // have anything live left to show. Safe to call unconditionally for every tournament type
  // (including TEAM, where `tournament.matches` is always empty): the cross-reference below
  // against `tournament.matches` naturally yields nothing for a team tournament, the same
  // mechanism that keeps every live-scoring sub-step scoped to individual matches only.
  const { data: liveSnapshot } = useLiveTournamentSnapshot(id, tournament?.status !== 'COMPLETED')
  const user = useAuthStore((state) => state.user)
  const isPlayer = user?.role === 'PLAYER'
  useCourtChangeAlerts(tournament?.courts ?? [], tournament?.matches ?? [])

  // Same registrations query HeroRegistrationBlock uses below -- React Query dedupes the
  // identical key, so this costs nothing extra. Keyed off the route param rather than
  // `tournament.id` so it's available before the tournament itself has loaded.
  const { data: myRegistrations } = useMyRegistrations(isPlayer)
  const myPlayerId = myRegistrations?.find((r) => r.tournament_id === id)?.player_id
  const showMyMatchesTab = !!myPlayerId
  // A small, static nudge toward the tab rather than the louder animate-ping treatment used
  // for a genuinely live match elsewhere on this page -- just enough to catch the eye without
  // demanding it, and only shown when there's actually something unplayed to look at.
  const hasPendingMyMatch = showMyMatchesTab && (tournament?.matches ?? []).some(
    (m) => !m.is_completed && (m.player1_id === myPlayerId || m.player2_id === myPlayerId)
  )

  const [searchParams, setSearchParams] = useSearchParams()
  const requestedTab = searchParams.get('tab')
  const rawTab: TabValue = (TAB_VALUES as readonly string[]).includes(requestedTab ?? '') ? (requestedTab as TabValue) : 'overview'
  const tab: TabValue = rawTab === 'mine' && !showMyMatchesTab ? 'overview' : rawTab
  function setTab(value: string) {
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev)
        next.set('tab', value)
        return next
      },
      { replace: true }
    )
  }
  function tabHref(value: TabValue) {
    const next = new URLSearchParams(searchParams)
    next.set('tab', value)
    return `?${next.toString()}`
  }

  if (isLoading) return <TournamentLiveSkeleton />
  if (isError && !tournament && !(axios.isAxiosError(error) && error.response?.status === 404)) {
    return <ErrorState description="Check your connection and try again." onRetry={() => refetch()} />
  }
  if (!tournament) {
    return <EmptyState icon={Trophy} title="Tournament not found" description="It may have been removed, or the link is off." />
  }

  const playersById = new Map(tournament.players.map((p) => [p.id, p]))

  // Cross-referencing against `tournament.matches` by id is what naturally excludes team-tie
  // games (they live in `tournament.team_ties`, not `tournament.matches`, so their live
  // snapshot entries never match anything here) without needing a new marker on the snapshot
  // payload itself -- see Phase 2.3's own plan note on why this falls out for free. Keyed by
  // id (not just filtered to a list) so both the Overview "Live now" section and
  // MyMatchesList's per-row lookup (Phase 2.3.2) share the exact same derivation.
  const individualMatchIds = new Set(tournament.matches.map((m) => m.id))
  const liveMatchesById = new Map(
    (liveSnapshot?.matches ?? [])
      .filter((m) => m.status === 'IN_PROGRESS' && individualMatchIds.has(m.id))
      .map((m) => [m.id, m])
  )
  const liveMatches = [...liveMatchesById.values()]

  const groupEntries = Object.entries(standings ?? {})
  // Team Friendly has no backend standings endpoint support (it's not a ranked bracket/
  // group format) — computed client-side from the same matches/players already on the
  // page, identically to the organiser-side StandingsView, so the two never disagree.
  const isTeamFriendly = tournament.format === 'TEAM_FRIENDLY'
  const isRoundRobin = tournament.format === 'ROUND_ROBIN'
  const isTeamTournament = tournament.tournament_type === 'TEAM'
  const realPlayers = tournament.players.filter((p) => !p.is_placeholder)
  const discipline = disciplineLabel(tournament, isTeamTournament)
  const format = formatMeta[tournament.format]
  const category = tournament.category ? categoryMeta[tournament.category] : null
  const crossoverMatches = tournament.matches.filter((m) => m.stage === 'CROSSOVER')
  const teamFriendlyTeamRows = isTeamFriendly ? computeTeamStandings(realPlayers, crossoverMatches) : []
  const teamFriendlyIndividualRows = isTeamFriendly ? computeStandings(realPlayers, crossoverMatches) : []
  // Mirrors the knockout podium's "show it the moment it's decided" behavior below —
  // the whole roster can finish its matches before the organiser clicks "End tournament".
  const allCrossoverMatchesDecided = crossoverMatches.length > 0 && crossoverMatches.every((m) => m.is_completed)
  // Round Robin has no backend standings endpoint either (not a ranked bracket/group format) —
  // computed client-side identically to Team Friendly above, individual-only (no team split).
  const roundRobinMatches = tournament.matches.filter((m) => m.stage === 'ROUND_ROBIN')
  const roundRobinRows = isRoundRobin ? computeStandings(realPlayers, roundRobinMatches) : []
  // Mirrors the Team Friendly podium above -- round robin has no bracket final to key off,
  // so the champion is simply rank 1 of the standings once every match has a result.
  const allRoundRobinMatchesDecided = roundRobinMatches.length > 0 && roundRobinMatches.every((m) => m.is_completed)
  // Fixtures/standings only mean anything once a schedule has actually been generated
  // (matches exist) — a DRAFT tournament has neither yet.
  const hasSchedule = tournament.matches.length > 0 || tournament.team_ties.length > 0
  const notStarted = tournament.status === 'DRAFT' || tournament.status === 'SCHEDULING'
  // The final can be decided before the organiser gets around to clicking "End tournament",
  // so show the podium as soon as it's played rather than waiting on tournament.status.
  const podium = finalPodium(tournament.matches)
  const knockoutTies = tournament.team_ties.filter((tie) => tie.stage === 'KNOCKOUT')
  const finalTie = knockoutTies.length
    ? knockoutTies.find((tie) => tie.round_num === Math.max(...knockoutTies.map((tie) => tie.round_num)))
    : undefined
  const teamsById = new Map(tournament.teams.map((team) => [team.id, team]))
  const teamChampion = finalTie?.is_completed && finalTie.winner_team_id ? teamsById.get(finalTie.winner_team_id)?.name : null
  const runnerUpId = finalTie?.winner_team_id === finalTie?.team1_id ? finalTie?.team2_id : finalTie?.team1_id
  const teamRunnerUp = runnerUpId ? teamsById.get(runnerUpId)?.name ?? null : null
  const teamGroupIds = new Set(tournament.team_ties.filter((tie) => tie.stage === 'GROUP' && tie.group_id).map((tie) => tie.group_id!))
  const numGroups = isTeamTournament ? teamGroupIds.size : groupEntries.length
  const groupedTeamIds = new Set(tournament.team_ties.filter((tie) => tie.stage === 'GROUP').flatMap((tie) => [tie.team1_id, tie.team2_id]).filter((id): id is string => !!id && !id.startsWith('TBD')))
  const avgGroupSize = numGroups > 0 ? Math.round((isTeamTournament ? groupedTeamIds.size : realPlayers.length) / numGroups) : 0
  const swissRounds = isTeamTournament
    ? new Set(tournament.team_ties.filter((tie) => tie.stage === 'SWISS').map((tie) => tie.round_num)).size
    : new Set(tournament.matches.filter((m) => m.stage !== 'KNOCKOUT').map((m) => m.round_num)).size

  // Once a result is decided, the podium/result card takes this slot instead of the teaser
  // below it -- but FormatOverviewBlock still renders beneath it either way, see the
  // "Overview" tab JSX below.
  const winnerCard = isTeamTournament && teamChampion ? (
    <Card className="relative overflow-hidden p-6 sm:p-8">
      <MedalPodium
        horizontal
        eyebrow={tournament.status === 'COMPLETED' ? 'Tournament complete' : 'Final decided'}
        champion={teamChampion}
        runnerUp={teamRunnerUp}
      />
    </Card>
  ) : podium.first ? (
    <CompletedPodium tournament={tournament} playersById={playersById} podium={{ first: podium.first, second: podium.second }} />
  ) : isTeamFriendly && allCrossoverMatchesDecided ? (
    <TeamFriendlyResultCard rows={teamFriendlyTeamRows} />
  ) : isRoundRobin && allRoundRobinMatchesDecided && roundRobinRows.length > 0 ? (
    <RoundRobinResultCard tournament={tournament} rows={roundRobinRows} />
  ) : null

  return (
    <div className="space-y-3">
      <section className="bg-tournament-hero relative -mx-4 -mt-7 animate-fade-up overflow-hidden px-4 pb-6 pt-4 text-court-cream sm:-mx-6 sm:px-6 lg:-mx-10 lg:-mt-9 lg:px-10 lg:pb-8 lg:pt-6">
        <div className="relative mx-auto max-w-[680px]">
          <div className="flex items-center justify-between gap-2">
            <Link
              to="/tournaments"
              className="-my-1.5 inline-flex min-h-11 items-center gap-1.5 font-sans text-xs font-semibold text-court-cream/70 transition-colors hover:text-court-cream"
            >
              <ArrowLeft className="size-3.5" />
              All tournaments
            </Link>

            {notStarted && tournament.registration_status === 'OPEN' ? (
              <RegistrationStatusBadge status="OPEN" className="rounded-full" />
            ) : (
              <TournamentStatusBadge status={tournament.status} />
            )}
          </div>

          <h1 className="mt-1.5 font-display text-3xl leading-[1.05] tracking-tight text-court-cream sm:text-4xl">
            {tournament.name}
          </h1>

          <div className="mt-2 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-court-cream/65">
            {category && (
              <span className="inline-flex items-center gap-1 font-semibold text-ember-400">
                <category.icon className="size-3.5" aria-hidden="true" />
                {category.label}
              </span>
            )}
            {category && <span aria-hidden="true">·</span>}
            <span>{format.label}</span>
            <span aria-hidden="true">·</span>
            <span>{discipline}</span>
          </div>

          <div className="mt-4 grid grid-cols-2 gap-x-3 gap-y-5 rounded-2xl border border-white/10 bg-white/[0.06] p-5 sm:flex sm:flex-wrap sm:items-center sm:gap-3">
            <InfoPill icon={MapPin} label="Venue" value={tournament.venue ?? 'Venue TBD'} className="min-w-0 sm:min-w-[140px] sm:flex-1" />
            <div className="hidden h-8 w-px shrink-0 bg-white/10 sm:block" />
            <InfoPill
              icon={CalendarDays}
              label="Date"
              value={tournament.tournament_date ? formatPlainDate(tournament.tournament_date) : 'Date TBD'}
              className="min-w-0 sm:min-w-[140px] sm:flex-1"
            />
            <div className="hidden h-8 w-px shrink-0 bg-white/10 sm:block" />
            <InfoPill icon={Swords} label="Discipline" value={discipline} className="min-w-0 sm:min-w-[140px] sm:flex-1" />
            <div className="hidden h-8 w-px shrink-0 bg-white/10 sm:block" />
            <InfoPill
              icon={Users}
              label={isTeamTournament ? 'Teams' : 'Players'}
              value={
                isTeamTournament
                  ? `${tournament.teams.length}`
                  : tournament.max_players
                    ? `${realPlayers.length} / ${tournament.max_players}`
                    : `${realPlayers.length}`
              }
              className="min-w-0 sm:min-w-[100px] sm:flex-1"
            />
          </div>

          {notStarted && !isTeamTournament && <HeroRegistrationBlock tournament={tournament} />}
        </div>
        {/* Fades the hero's grey floor out into the page's black background instead of
            cutting off on a hard edge. */}
        <div className="pointer-events-none absolute inset-x-0 bottom-0 z-base h-6 bg-gradient-to-b from-transparent to-ink" />
      </section>

      <div className="mx-auto max-w-[680px] space-y-5">
        {isTeamTournament && isPlayer && <CaptainLineupPanel tournamentId={tournament.id} teams={tournament.teams} players={tournament.players} />}
        {hasSchedule ? (
          <Tabs value={tab} onValueChange={setTab}>
            {/* Native-feeling segmented control, matching the sliding-pill tab language used
                elsewhere in the app (fixture-visualizer, schedule-summary-tab) rather than a
                desktop-web underline tab -- this is the page's primary navigation. flex-1 fills
                the row evenly when the tabs fit; once "My matches" pushes past the container's
                width, the base TabsList's overflow-x-auto takes over instead of squeezing text. */}
            <TabsList className="flex w-full items-center gap-1">
              <TabsTrigger value="overview" className="flex-1">
                Overview
              </TabsTrigger>
              <TabsTrigger value="fixtures" className="flex-1">
                Fixtures
              </TabsTrigger>
              <TabsTrigger value="standings" className="flex-1">
                Standings
              </TabsTrigger>
              {showMyMatchesTab && (
                <TabsTrigger value="mine" className="relative flex-1">
                  My matches
                  {hasPendingMyMatch && tab !== 'mine' && (
                    <span className="absolute right-1 top-1 size-1.5 rounded-full bg-ember-500 sm:right-1.5 sm:top-1.5" aria-hidden="true" />
                  )}
                </TabsTrigger>
              )}
            </TabsList>

            <TabsContent value="overview" className="space-y-6">
              {notStarted ? (
                <>
                  <FormatOverviewBlock format={tournament.format} isTeam={isTeamTournament} numGroups={numGroups} avgGroupSize={avgGroupSize} swissRounds={swissRounds} />
                  {isTeamFriendly && <TeamRosterCard players={realPlayers} />}
                </>
              ) : (
                <div className="space-y-6">
                  {liveMatches.length > 0 && (
                    <div className="space-y-3">
                      <Eyebrow>Right now</Eyebrow>
                      <h2 className="font-display text-2xl leading-none tracking-tight text-court-cream sm:text-3xl">Live now</h2>
                      <div className="space-y-3">
                        {liveMatches.map((m) => (
                          <LiveMatchCard key={m.id} match={m} bestOf={liveSnapshot?.best_of} />
                        ))}
                      </div>
                    </div>
                  )}
                  {winnerCard}
                  <FormatOverviewBlock format={tournament.format} isTeam={isTeamTournament} numGroups={numGroups} avgGroupSize={avgGroupSize} swissRounds={swissRounds} />

                  {!winnerCard && (
                    <>
                      {isTeamTournament ? (
                        <div>
                          <Eyebrow>Teams</Eyebrow>
                          <h2 className="mb-3 font-display text-2xl leading-none tracking-tight text-court-cream sm:text-3xl">Team fixtures</h2>
                          <TeamFixtureVisualizer ties={tournament.team_ties} teams={tournament.teams} players={tournament.players} courts={tournament.courts} />
                        </div>
                      ) : isTeamFriendly ? (
                        <div>
                          <Eyebrow>Teams</Eyebrow>
                          <h2 className="mb-3 font-display text-2xl leading-none tracking-tight text-court-cream sm:text-3xl">Team rosters</h2>
                          <TeamRosterCard players={realPlayers} />
                        </div>
                      ) : isRoundRobin ? (
                        <div className="space-y-3">
                          <div>
                            <Eyebrow>Every point counts</Eyebrow>
                            <h2 className="font-display text-2xl leading-none tracking-tight text-court-cream sm:text-3xl">Standings at a glance</h2>
                          </div>
                          {roundRobinRows.length > 0 ? (
                            <GroupStandingsTable title="Standings" rows={roundRobinRows.slice(0, 5)} qualifySlots={0} />
                          ) : (
                            <EmptyState icon={Trophy} title="No standings yet" description="Standings appear once matches are completed." />
                          )}
                          {roundRobinRows.length > 0 && (
                            <Link
                              to={tabHref('standings')}
                              className="flex w-full items-center justify-center gap-1.5 py-2 font-display text-lg text-court-cream transition-colors hover:text-ember-500"
                            >
                              All standings <ArrowRight className="size-4" />
                            </Link>
                          )}
                        </div>
                      ) : (
                        <div className="space-y-3">
                          <div>
                            <Eyebrow>Group stage</Eyebrow>
                            <h2 className="font-display text-2xl leading-none tracking-tight text-court-cream sm:text-3xl">Standings at a glance</h2>
                          </div>
                          {standingsLoading && groupEntries.length === 0 ? (
                            <StandingsTableSkeleton />
                          ) : standingsError && groupEntries.length === 0 ? (
                            <ErrorState description="Check your connection and try again." onRetry={() => refetchStandings()} />
                          ) : groupEntries.length > 0 ? (
                            <PublicStandingsTable title={groupEntries[0][0]} rows={groupEntries[0][1].slice(0, 5)} />
                          ) : (
                            <EmptyState icon={Trophy} title="No standings yet" description="Standings appear once matches are completed." />
                          )}
                          {groupEntries.length > 0 && (
                            <Link
                              to={tabHref('standings')}
                              className="flex w-full items-center justify-center gap-1.5 py-2 font-display text-lg text-court-cream transition-colors hover:text-ember-500"
                            >
                              All standings <ArrowRight className="size-4" />
                            </Link>
                          )}
                        </div>
                      )}
                    </>
                  )}
                </div>
              )}
            </TabsContent>

            <TabsContent value="fixtures">
              {isTeamTournament
                ? <TeamFixtureVisualizer ties={tournament.team_ties} teams={tournament.teams} players={tournament.players} courts={tournament.courts} />
                : <FixtureVisualizer format={tournament.format} matches={tournament.matches} players={tournament.players} courts={tournament.courts} />}
            </TabsContent>

            <TabsContent value="standings" className="space-y-5">
              <div>
                <Eyebrow>Every point counts</Eyebrow>
                <h2 className="font-display text-2xl leading-none tracking-tight text-court-cream sm:text-3xl">
                  {isTeamTournament ? 'Team standings' : isTeamFriendly ? 'Team & individual standings' : isRoundRobin ? 'Standings' : 'Group standings'}
                </h2>
              </div>
              {isTeamTournament ? <TeamStandingsView tournamentId={tournament.id} format={tournament.format} /> : isTeamFriendly ? (
                crossoverMatches.length === 0 ? (
                  <EmptyState icon={Trophy} title="No standings yet" description="Standings appear once matches are completed." />
                ) : (
                  <>
                    <TeamStandingsCard rows={teamFriendlyTeamRows} />
                    <GroupStandingsTable title="Individual standings" rows={teamFriendlyIndividualRows} qualifySlots={0} />
                  </>
                )
              ) : isRoundRobin ? (
                roundRobinMatches.length === 0 ? (
                  <EmptyState icon={Trophy} title="No standings yet" description="Standings appear once matches are completed." />
                ) : (
                  <GroupStandingsTable title="Standings" rows={roundRobinRows} qualifySlots={0} />
                )
              ) : standingsLoading && groupEntries.length === 0 ? (
                <div className="grid gap-5 md:grid-cols-2">
                  {Array.from({ length: 2 }).map((_, i) => (
                    <StandingsTableSkeleton key={i} />
                  ))}
                </div>
              ) : standingsError && groupEntries.length === 0 ? (
                <ErrorState description="Check your connection and try again." onRetry={() => refetchStandings()} />
              ) : groupEntries.length === 0 ? (
                <EmptyState icon={Trophy} title="No standings yet" description="Standings appear once matches are completed." />
              ) : (
                <div className="grid gap-5 md:grid-cols-2">
                  {groupEntries.map(([groupId, rows]) => (
                    <PublicStandingsTable key={groupId} title={groupId} rows={rows} />
                  ))}
                </div>
              )}
            </TabsContent>

            {showMyMatchesTab && myPlayerId && (
              <TabsContent value="mine" className="space-y-5">
                <div>
                  <Eyebrow>Your schedule</Eyebrow>
                  <h2 className="font-display text-2xl leading-none tracking-tight text-court-cream sm:text-3xl">My matches</h2>
                </div>
                <MyMatchesList
                  matches={tournament.matches}
                  playersById={playersById}
                  courts={tournament.courts}
                  myPlayerId={myPlayerId}
                  liveMatchesById={liveMatchesById}
                  bestOf={liveSnapshot?.best_of}
                />
              </TabsContent>
            )}
          </Tabs>
        ) : (
          <div className="space-y-6">
            <FormatOverviewBlock format={tournament.format} isTeam={isTeamTournament} numGroups={numGroups} avgGroupSize={avgGroupSize} swissRounds={swissRounds} />
            {isTeamFriendly && <TeamRosterCard players={realPlayers} />}
          </div>
        )}
      </div>
    </div>
  )
}

// Matches PublicStandingsTable's/TeamStandingsView's card shape so the swap from skeleton to
// real data doesn't shift layout -- shown only while the standings query has no cached data yet
// (not on its background 45s poll, which never re-enters isLoading).
function StandingsTableSkeleton() {
  return (
    <div className="overflow-hidden rounded-2xl border border-white/14 bg-ink-card p-4" aria-busy="true">
      <Skeleton className="h-5 w-32" />
      <div className="mt-4 space-y-2.5">
        {Array.from({ length: 4 }).map((_, i) => (
          <Skeleton key={i} className="h-6 w-full" aria-hidden="true" />
        ))}
      </div>
    </div>
  )
}

function Eyebrow({ children }: { children: string }) {
  return <p className="mb-1 font-sans text-[11px] font-bold uppercase tracking-[.16em] text-ember-500">{children}</p>
}

function FormatStrip({
  format,
  isTeam,
  numGroups,
  avgGroupSize,
  swissRounds,
}: {
  format: TournamentFormat
  isTeam: boolean
  numGroups: number
  avgGroupSize: number
  swissRounds: number
}) {
  if (format === 'TEAM_FRIENDLY') {
    return (
      <div className="rounded-2xl border border-white/10 bg-ink-card p-5">
        <StepBlock n="01" icon={Users} title="Crossover matches" subtitle="Team A vs Team B · singles only" />
      </div>
    )
  }

  if (format === 'KNOCKOUT') {
    return <div className="rounded-2xl border border-white/10 bg-ink-card p-5"><StepBlock n="01" icon={GitBranch} title="Knockout bracket" subtitle="Win to advance · loss means elimination" /></div>
  }

  if (format === 'ROUND_ROBIN') {
    return (
      <div className="rounded-2xl border border-white/10 bg-ink-card p-5">
        <StepBlock n="01" icon={Repeat} title="Round robin matches" subtitle="Everyone plays an equal, random set of opponents" />
      </div>
    )
  }

  const [step1, step2] =
    format === 'SWISS_KNOCKOUT'
      ? [
          { icon: Network, title: 'Swiss rounds', subtitle: `${swissRounds || '—'} rounds · paired by record` },
          { icon: GitBranch, title: 'Knockout', subtitle: 'Top finishers · semi-finals + final' },
        ]
      : [
          { icon: Network, title: 'Group stage', subtitle: `${numGroups || '—'} groups · ${avgGroupSize || '—'} ${isTeam ? 'teams' : 'players'} each` },
          { icon: GitBranch, title: 'Knockout', subtitle: 'Top 2 · semi-finals + final' },
        ]

  return (
    <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-3 rounded-2xl border border-white/10 bg-ink-card p-5">
      <StepBlock n="01" icon={step1.icon} title={step1.title} subtitle={step1.subtitle} />
      <ArrowRight className="size-5 shrink-0 text-ember-500" />
      <StepBlock n="02" icon={step2.icon} title={step2.title} subtitle={step2.subtitle} align="right" />
    </div>
  )
}

function StepBlock({
  n,
  icon: Icon,
  title,
  subtitle,
  align = 'left',
}: {
  n: string
  icon: typeof Network
  title: string
  subtitle: string
  align?: 'left' | 'right'
}) {
  return (
    <div className={cn('flex min-w-0 flex-col gap-2', align === 'right' && 'items-end text-right')}>
      <div className={cn('flex items-center gap-2', align === 'right' && 'flex-row-reverse')}>
        <Icon className="size-5 shrink-0 text-ember-500" />
        <span className="font-display text-3xl leading-none text-court-cream/60">{n}</span>
      </div>
      <h4 className="font-display text-[22px] leading-none text-court-cream">{title}</h4>
      <p className="text-xs text-court-cream/60">{subtitle}</p>
    </div>
  )
}

/** Countdown + register CTA, rendered directly on the hero floor with no outer card wrapper. */
function HeroRegistrationBlock({ tournament }: { tournament: PublicTournamentDetail }) {
  // Lazy initializer runs once on mount rather than on every render — good enough for a
  // "is this within a month" gate that only needs to settle once per page load.
  const [renderedAt] = useState(() => Date.now())
  const earliestMatchStart = tournament.matches
    .map((m) => m.scheduled_start_time)
    .filter((t): t is string => !!t)
    .sort()[0]
  const target = countdownTarget(tournament.tournament_date, earliestMatchStart)
  const msUntil = target ? target.getTime() - renderedAt : null
  const showCountdown =
    tournament.registration_status === 'OPEN' && target !== null && msUntil !== null && msUntil < COUNTDOWN_WINDOW_MS

  const user = useAuthStore((s) => s.user)
  const isPlayer = user?.role === 'PLAYER'
  const { data: myRegistrations } = useMyRegistrations(isPlayer)
  const alreadyRegistered = myRegistrations?.some((r) => r.tournament_id === tournament.id) ?? false
  const selfRegister = useSelfRegister(tournament.id)
  const realPlayersCount = tournament.players.filter((p) => !p.is_placeholder).length
  const isFull = tournament.max_players != null && realPlayersCount >= tournament.max_players
  const online = useOnlineStatus()

  return (
    <div className="mt-4 space-y-3">
      {showCountdown && target ? (
        <Countdown target={target} variant="light" />
      ) : (
        <p className="font-sans text-sm text-court-cream/60">
          {tournament.tournament_date ? `Kicks off ${formatPlainDate(tournament.tournament_date)}.` : 'Date to be announced.'}
        </p>
      )}

      <div>
        {alreadyRegistered ? (
          <div className="inline-flex h-11 w-full items-center justify-center gap-2 rounded-xl border border-success/25 bg-success/10 px-4 font-sans text-xs font-bold uppercase tracking-wide text-court-cream sm:w-auto">
            <CheckCircle2 className="size-4 text-success" /> You&apos;re registered
          </div>
        ) : tournament.registration_status === 'NOT_OPEN' ? (
          <div className="inline-flex h-11 w-full items-center justify-center rounded-xl border border-white/10 bg-white/5 px-4 font-sans text-xs font-bold uppercase tracking-wide text-court-cream/70 sm:w-auto">
            Registrations will open soon
          </div>
        ) : tournament.registration_status === 'CLOSED' ? (
          <div className="inline-flex h-11 w-full items-center justify-center rounded-xl border border-white/10 bg-white/5 px-4 font-sans text-xs font-bold uppercase tracking-wide text-court-cream/70 sm:w-auto">
            {isFull ? 'Registrations are closed — tournament full' : 'Registrations are closed'}
          </div>
        ) : isPlayer ? (
          <>
            <Button
              size="lg"
              className="w-full sm:w-auto"
              loading={selfRegister.isPending}
              disabled={!online}
              onClick={() =>
                selfRegister.mutate(undefined, {
                  onSuccess: () => toast.success('Registered! See you on court.'),
                  onError: (err) => toast.error(extractErrorMessage(err)),
                })
              }
            >
              {online ? 'Register now' : "Offline — can't register"}
              {online && <ArrowRight className="size-4" />}
            </Button>
            {!online && <p className="mt-2 text-xs font-semibold text-warning">Reconnect to register.</p>}
          </>
        ) : (
          <Button asChild size="lg" className="w-full sm:w-auto">
            <Link to="/players">
              Sign in to register
              <ArrowRight className="size-4" />
            </Link>
          </Button>
        )}
      </div>
    </div>
  )
}

/** The "how this format works" blurb, shared between a pre-schedule overview and the post-start Overview tab. */
function FormatOverviewBlock({
  format,
  isTeam,
  numGroups,
  avgGroupSize,
  swissRounds,
}: {
  format: TournamentFormat
  isTeam: boolean
  numGroups: number
  avgGroupSize: number
  swissRounds: number
}) {
  return (
    <div className="space-y-6">
      <div>
        <Eyebrow>The format</Eyebrow>
        <h2 className="font-display text-2xl leading-none tracking-tight text-court-cream sm:text-3xl">The road to the final</h2>
      </div>

      <FormatStrip format={format} isTeam={isTeam} numGroups={numGroups} avgGroupSize={avgGroupSize} swissRounds={swissRounds} />

      <p className="font-sans text-sm leading-[1.65] text-court-cream/60">{formatCopy(format, isTeam).howItWorks}</p>

      <details className="border-t border-white/10 pt-3">
        <summary className="cursor-pointer font-sans text-sm font-bold text-court-cream">
          How standings are calculated
        </summary>
        <p className="mt-2 font-sans text-sm leading-[1.65] text-court-cream/60">{formatCopy(format, isTeam).standings}</p>
      </details>
    </div>
  )
}

function formatCopy(format: TournamentFormat, isTeam: boolean) {
  if (!isTeam) return formatMeta[format]
  if (format === 'GROUP_KNOCKOUT') return {
    howItWorks: 'Teams are split into groups and play every other team in their group once. The top two teams from each group advance to a single-elimination bracket.',
    standings: 'Group standings rank teams by tie points (1 per win, 1 each for a draw), then head-to-head for a two-team tie, game difference, rally point difference, and seed.',
  }
  if (format === 'SWISS_KNOCKOUT') return {
    howItWorks: 'Teams play a fixed number of Swiss rounds. Each round pairs teams with similar records without repeating an opponent, then the top teams advance to a knockout bracket.',
    standings: 'Swiss standings rank teams by tie points, then Buchholz, Sonneborn-Berger, game difference, rally point difference, and seed.',
  }
  if (format === 'KNOCKOUT') return {
    howItWorks: 'Teams play a single-elimination bracket. Win the tie to advance; a loss ends the run.',
    standings: 'There is no standings table in a knockout tournament. The bracket determines the champion.',
  }
  return formatMeta[format]
}

function CompletedPodium({
  tournament,
  playersById,
  podium: { first, second },
}: {
  tournament: PublicTournamentDetail
  playersById: Map<string, { name: string; is_placeholder?: boolean }>
  podium: { first: string; second: string | null }
}) {
  return (
    <Card className="relative overflow-hidden p-6 sm:p-8">
      <MedalPodium
        horizontal
        eyebrow={tournament.status === 'COMPLETED' ? 'Tournament complete' : 'Final decided'}
        champion={playerLabel(first, playersById)}
        runnerUp={second ? playerLabel(second, playersById) : null}
      />
    </Card>
  )
}

function TeamFriendlyResultCard({ rows }: { rows: TeamStandingRow[] }) {
  const [a, b] = rows
  const winner = leadingTeam(a, b)

  if (!winner) {
    return (
      <Card className="relative overflow-hidden p-6 text-center sm:p-8">
        <Eyebrow>Tournament complete</Eyebrow>
        <h3 className="mt-1 font-display text-2xl leading-none text-court-cream">It&apos;s a tie!</h3>
        <p className="mt-2 font-sans text-sm text-court-cream/60">
          Team A and Team B finished level — {a.matchesWon} matches won each, same point difference.
        </p>
      </Card>
    )
  }

  const winnerRow = winner === 'A' ? a : b
  const loserRow = winner === 'A' ? b : a
  const record =
    winnerRow.matchesWon !== loserRow.matchesWon
      ? `${winnerRow.matchesWon}–${loserRow.matchesWon} on matches won`
      : `${winnerRow.matchesWon}–${loserRow.matchesWon} matches, decided on point difference (${winnerRow.pointDiff >= 0 ? '+' : ''}${winnerRow.pointDiff} vs ${loserRow.pointDiff >= 0 ? '+' : ''}${loserRow.pointDiff})`

  return (
    <Card className="relative overflow-hidden p-6 sm:p-8">
      <MedalPodium horizontal eyebrow="Tournament complete" champion={`Team ${winner}`} runnerUp={`Team ${winner === 'A' ? 'B' : 'A'}`} />
      <p className="mt-4 text-center font-sans text-sm text-court-cream/60">{record}</p>
    </Card>
  )
}

function RoundRobinResultCard({ tournament, rows }: { tournament: PublicTournamentDetail; rows: StandingRow[] }) {
  const [champion, runnerUp] = rows
  return (
    <Card className="relative overflow-hidden p-6 sm:p-8">
      <MedalPodium
        horizontal
        eyebrow={tournament.status === 'COMPLETED' ? 'Tournament complete' : 'Final standings decided'}
        champion={champion.name}
        runnerUp={runnerUp?.name ?? null}
      />
    </Card>
  )
}

function TeamRosterCard({ players }: { players: Player[] }) {
  const teamA = players.filter((p) => p.team === 'A')
  const teamB = players.filter((p) => p.team === 'B')

  return (
    <div className="overflow-hidden border border-white/14 bg-ink-card">
      <div className="bg-ink px-4 py-2.5">
        <h4 className="font-display text-xl leading-none text-court-cream">Team rosters</h4>
      </div>
      <div className="grid grid-cols-2 divide-x divide-white/14">
        <RosterColumn label="Team A" players={teamA} />
        <RosterColumn label="Team B" players={teamB} />
      </div>
    </div>
  )
}

function RosterColumn({ label, players }: { label: string; players: Player[] }) {
  return (
    <div className="min-w-0 p-4">
      <p className="mb-2 font-sans text-[11px] font-bold uppercase tracking-wide text-ember-500">
        {label} · {players.length}
      </p>
      <ul className="space-y-1.5">
        {players.map((p) => (
          <li key={p.id} className="flex items-center gap-1.5 font-sans text-sm text-court-cream/85">
            <span className="truncate">{p.name}</span>
            {p.is_withdrawn && <UserX className="size-3 shrink-0 text-danger" />}
          </li>
        ))}
      </ul>
    </div>
  )
}
