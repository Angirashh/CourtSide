import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowRight, CalendarDays, CheckCircle2, MapPin, Play, Radio, Trophy } from 'lucide-react'
import { usePublicTournaments } from '@/hooks/use-public'
import { useLiveTournamentSnapshot } from '@/hooks/use-live-tournament-snapshot'
import { useMyRegistrations } from '@/hooks/use-player-auth'
import { useAuthStore } from '@/stores/auth-store'
import { BrandIntro, useShouldPlayIntro } from '@/components/brand/brand-intro'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Carousel } from '@/components/ui/carousel'
import { Countdown } from '@/components/ui/countdown'
import { EmptyState } from '@/components/ui/empty-state'
import { ErrorState } from '@/components/ui/error-state'
import { LiveMatchCard } from '@/components/public/live-match-card'
import { NextMatchBar } from '@/components/public/sticky-next-match-bar'
import { PublicTournamentCard, PublicTournamentCardSkeleton } from '@/components/public/public-tournament-card'
import { Skeleton, SkeletonCard } from '@/components/ui/skeleton'
import { MedalPodium } from '@/components/public/medal-podium'
// Hidden for now — didn't look good. import { MatchProgressBar } from '@/components/public/match-progress-bar'
import { categoryMeta } from '@/lib/tournament-category'
import { countdownTarget, formatPlainDate, formatPlainWeekday, formatTime, prettifyPlaceholderName } from '@/lib/utils'
import type { PublicCourtQueue, PublicTournamentSummary } from '@/types/api'

export function LandingPage() {
  const { data: tournaments, isLoading, isError, refetch } = usePublicTournaments()
  const shouldPlayIntro = useShouldPlayIntro()
  const [introDone, setIntroDone] = useState(false)

  const live = tournaments?.filter((t) => t.status === 'IN_PROGRESS') ?? []
  const upcoming = (tournaments ?? [])
    .filter((t) => t.status === 'DRAFT' || t.status === 'SCHEDULING')
    .sort((a, b) => (a.tournament_date ?? '9999').localeCompare(b.tournament_date ?? '9999'))
  const openForRegistration = upcoming.filter((t) => t.registration_status === 'OPEN')
  const notYetOpen = upcoming.filter((t) => t.registration_status !== 'OPEN')
  const completed = (tournaments ?? [])
    .filter((t) => t.status === 'COMPLETED')
    .sort((a, b) => (b.tournament_date ?? '').localeCompare(a.tournament_date ?? ''))

  if (isLoading) {
    return (
      <div className="mx-auto max-w-[1400px] space-y-10">
        {shouldPlayIntro && !introDone && <BrandIntro onDone={() => setIntroDone(true)} />}
        <div className="space-y-6">
          <SkeletonCard className="h-64 space-y-3 sm:h-72">
            <Skeleton className="h-5 w-32 rounded-full" />
            <Skeleton className="h-8 w-2/3" />
            <Skeleton className="h-4 w-1/2" />
          </SkeletonCard>
          <div className="grid gap-4 sm:grid-cols-2">
            <SkeletonCard className="h-40 space-y-3">
              <Skeleton className="h-5 w-24 rounded-full" />
              <Skeleton className="h-6 w-3/4" />
              <Skeleton className="h-4 w-1/2" />
            </SkeletonCard>
            <SkeletonCard className="h-40 space-y-3">
              <Skeleton className="h-5 w-24 rounded-full" />
              <Skeleton className="h-6 w-3/4" />
              <Skeleton className="h-4 w-1/2" />
            </SkeletonCard>
          </div>
        </div>
        <section>
          <ArchiveHeading />
          <div className="grid gap-4 sm:grid-cols-2">
            {Array.from({ length: 2 }).map((_, i) => (
              <PublicTournamentCardSkeleton key={i} />
            ))}
          </div>
        </section>
      </div>
    )
  }

  if (isError && !tournaments) {
    return (
      <div className="mx-auto max-w-[1400px] py-10">
        <ErrorState
          title="Couldn't load tournaments"
          description="Check your connection and try again."
          onRetry={() => refetch()}
        />
      </div>
    )
  }

  return (
    <div className="mx-auto max-w-[1400px] space-y-10">
      {shouldPlayIntro && !introDone && <BrandIntro onDone={() => setIntroDone(true)} />}
      <BrandHero liveTournaments={live} hasOpenRegistration={openForRegistration.length > 0} />

      {live.length > 0 && (
        <section id="live-now" className="scroll-mt-20 lg:scroll-mt-24">
          <LiveSectionHeading count={live.length} />
          <div className="space-y-4">
            {live.map((t) => (
              <div
                key={t.id}
                className="overflow-hidden rounded-2xl border border-white/10 bg-live-band p-4 shadow-lg sm:p-6"
              >
                <OnCourtCard tournament={t} />
              </div>
            ))}
          </div>
        </section>
      )}

      {openForRegistration.length > 0 && (
        <section id="open-registration">
          <p className="mb-1 font-mono text-[11px] uppercase tracking-[.2em] text-ember-500">Entries closing soon</p>
          <h2 className="mb-5 font-display text-2xl leading-none tracking-tight text-court-cream sm:text-3xl">Claim your spot</h2>
          <div className="grid gap-4 lg:grid-cols-2">
            {openForRegistration.map((t) => (
              <OpenRegistrationCard key={t.id} tournament={t} />
            ))}
          </div>
        </section>
      )}

      {notYetOpen.length > 0 && (
        <section>
          <div className="mb-5 flex items-end justify-between gap-4">
            <div>
              <p className="mb-1 font-mono text-[11px] uppercase tracking-[.2em] text-ember-500">Next on the radar</p>
              <h2 className="font-display text-2xl leading-none tracking-tight text-court-cream sm:text-3xl">Upcoming</h2>
            </div>
            <Link to="/tournaments" className="hidden items-center gap-1 text-xs font-bold text-court-cream underline hover:text-ember-500 sm:flex">
              Full calendar <ArrowRight className="size-3.5" />
            </Link>
          </div>
          <Card className="divide-y divide-white/10 p-0">
            {notYetOpen.map((t) => (
              <UpcomingRow key={t.id} tournament={t} />
            ))}
          </Card>
        </section>
      )}

      {live.length === 0 && upcoming.length === 0 && (
        <Card className="flex flex-col items-center justify-center gap-2 p-6 py-10 text-center">
          <Trophy className="size-8 text-court-cream/60" />
          <p className="text-sm font-semibold text-court-cream/70">Nothing live or upcoming right now</p>
          <p className="text-xs text-court-cream/60">Check back soon, or browse the archive below.</p>
        </Card>
      )}

      <section>
        {completed.length === 0 ? (
          <>
            <ArchiveHeading />
            <EmptyState icon={Trophy} title="Nothing's wrapped up yet" description="Completed tournaments will show up here once one crowns a champion." />
          </>
        ) : (
          <Carousel renderControls={(controls) => <ArchiveHeading controls={controls} />}>
            {completed.slice(0, 2).map((t, i) => (
              <PublicTournamentCard key={t.id} tournament={t} delayMs={i * 60} />
            ))}
          </Carousel>
        )}
      </section>
    </div>
  )
}

/** Always-on brand hero; surfaces a quiet inline live status line above the eyebrow when live. */
function BrandHero({
  liveTournaments,
  hasOpenRegistration,
}: {
  liveTournaments: PublicTournamentSummary[]
  hasOpenRegistration: boolean
}) {
  const hasLive = liveTournaments.length > 0

  return (
    <section className="relative -mx-4 -mt-7 overflow-hidden bg-ink sm:-mx-6 lg:-mx-10 lg:-mt-9">
      <div
        className={
          hasLive
            ? 'relative bg-cover bg-center px-4 py-8 sm:px-6 sm:py-10 lg:px-10 lg:py-12'
            : 'relative bg-cover bg-center px-4 py-10 sm:px-6 sm:py-14 lg:px-10 lg:py-16'
        }
        style={{ backgroundImage: "url('/images/hero-rackets.jpg')" }}
      >
        <div className="absolute inset-0 bg-gradient-to-r from-ink via-ink/90 to-ink/20" />
        <div className="pointer-events-none absolute inset-x-0 bottom-0 h-20 bg-gradient-to-b from-transparent to-ink" />
        <div className="relative max-w-lg">
          {hasLive && <HeroLiveStrip tournaments={liveTournaments} />}
          <p className="font-mono text-[11px] uppercase tracking-[.2em] text-ember-500">For the love of badminton</p>
          <h1 className="mt-2.5 font-display text-4xl leading-[0.95] tracking-tight text-court-cream sm:text-5xl">
            Every rally.
            <br />
            <span className="text-ember-500">One place.</span>
          </h1>
          <p className="mt-3.5 max-w-md font-sans text-sm leading-relaxed text-court-cream/70">
            Register in seconds, follow live courtside scores point by point, and track every match on your player
            profile.
          </p>
          <p className="mt-2.5 text-xs font-semibold text-court-cream/60">
            Live brackets · Courtside scores · Player stats
          </p>
          <Button asChild variant={hasLive || hasOpenRegistration ? 'outline' : 'primary'} size="lg" className="mt-5 w-fit">
            <Link to="/tournaments">
              Browse calendar <ArrowRight className="size-4" />
            </Link>
          </Button>
        </div>
      </div>
    </section>
  )
}

function HeroLiveStrip({ tournaments }: { tournaments: PublicTournamentSummary[] }) {
  const first = tournaments[0]
  const totalCourts = tournaments.reduce((sum, t) => sum + (t.court_queues?.length ?? 0), 0)
  const headline = tournaments.length === 1 ? `${first.name} is live` : `${tournaments.length} tournaments live`

  function jumpToLive() {
    document.getElementById('live-now')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  return (
    <button
      type="button"
      onClick={jumpToLive}
      className="group mb-4 inline-flex max-w-full flex-wrap items-center gap-x-2 gap-y-1 rounded-sm text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ember-500"
    >
      <span className="relative flex size-2 shrink-0">
        <span className="absolute inline-flex size-full animate-ping rounded-full bg-signal opacity-75 motion-reduce:animate-none" />
        <span className="relative inline-flex size-2 rounded-full bg-signal" />
      </span>
      <span className="min-w-0 truncate text-xs font-semibold text-court-cream/90">{headline}</span>
      {totalCourts > 0 && (
        <span className="shrink-0 text-xs text-court-cream/60">
          · {totalCourts} {totalCourts === 1 ? 'court' : 'courts'}
        </span>
      )}
      <span className="shrink-0 text-court-cream/60" aria-hidden="true">—</span>
      <span className="inline-flex shrink-0 items-center gap-1 text-xs font-bold text-ember-400 transition-colors group-hover:text-ember-500">
        Watch
        <ArrowRight className="size-3.5 transition-transform duration-fast group-hover:translate-x-0.5" aria-hidden="true" />
      </span>
    </button>
  )
}

function LiveSectionHeading({ count }: { count: number }) {
  return (
    <div className="mb-4 flex items-center justify-between gap-4">
      <div className="flex items-center gap-2">
        <Radio className="size-4 animate-pulse text-signal" strokeWidth={2} />
        <p className="font-mono text-[11px] font-semibold uppercase tracking-[.2em] text-signal">On court now</p>
      </div>
      <Badge variant="live" pulse className="tabular-nums">
        {count} live
      </Badge>
    </div>
  )
}

const IMMINENT_COUNTDOWN_MS = 7 * 24 * 60 * 60 * 1000

function OpenRegistrationCard({ tournament }: { tournament: PublicTournamentSummary }) {
  const category = tournament.category ? categoryMeta[tournament.category] : null
  const target = countdownTarget(tournament.tournament_date, tournament.earliest_match_start_time)
  const [mountNow] = useState(() => Date.now())
  const remainingMs = target ? target.getTime() - mountNow : 0
  const showCountdown = remainingMs > 0 && remainingMs <= IMMINENT_COUNTDOWN_MS
  const daysAway = remainingMs > IMMINENT_COUNTDOWN_MS ? Math.ceil(remainingMs / 86_400_000) : null

  const user = useAuthStore((s) => s.user)
  const isPlayer = user?.role === 'PLAYER'
  const { data: myRegistrations } = useMyRegistrations(isPlayer)
  const alreadyRegistered = myRegistrations?.some((r) => r.tournament_id === tournament.id) ?? false

  return (
    <Card className="space-y-4 p-4 sm:p-5">
      <div>
        <div className="flex items-start justify-between gap-3">
          <h3 className="min-w-0 font-display text-2xl leading-tight tracking-tight text-court-cream sm:text-3xl">
            {tournament.name}
          </h3>
          {alreadyRegistered ? (
            <Badge variant="success" className="mt-1 shrink-0">
              <CheckCircle2 className="size-3" /> You&apos;re registered
            </Badge>
          ) : (
            <Badge variant="success" className="mt-1 shrink-0">
              Registration open
            </Badge>
          )}
        </div>

        <div className="mt-1.5 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-court-cream/60">
          {category && (
            <span className="inline-flex items-center gap-1 font-semibold text-ember-400">
              <category.icon className="size-3.5" aria-hidden="true" />
              {category.label}
            </span>
          )}
          <span>{formatLabel(tournament.format)}</span>
          <span>
            {tournament.max_players
              ? `${tournament.players_count} / ${tournament.max_players} spots`
              : `${tournament.players_count} player${tournament.players_count === 1 ? '' : 's'} registered`}
          </span>
          {daysAway !== null && <span>· Starts in {daysAway} days</span>}
        </div>
      </div>

      {showCountdown && target && <Countdown target={target} variant="light" />}

      <div className="grid grid-cols-2 divide-x divide-white/10 overflow-hidden rounded-xl border border-white/10 bg-ink-deep">
        <div className="min-w-0 p-3">
          <p className="flex items-center gap-1.5 font-mono text-[11px] font-bold uppercase tracking-[.14em] text-ember-500">
            <CalendarDays className="size-3.5" /> Date
          </p>
          <p className="mt-1 truncate font-display text-base text-court-cream">
            {tournament.tournament_date ? formatPlainDate(tournament.tournament_date) : 'TBD'}
          </p>
          <p className="mt-0.5 text-xs text-court-cream/60">
            {tournament.tournament_date ? formatPlainWeekday(tournament.tournament_date) : 'Date not set'}
          </p>
        </div>
        <div className="min-w-0 p-3">
          <p className="flex items-center gap-1.5 font-mono text-[11px] font-bold uppercase tracking-[.14em] text-ember-500">
            <MapPin className="size-3.5" /> Venue
          </p>
          <p className="mt-1 truncate font-display text-base text-court-cream">{tournament.venue ?? 'TBD'}</p>
          {tournament.venue_link ? (
            <a
              href={tournament.venue_link}
              target="_blank"
              rel="noopener noreferrer"
              className="mt-0.5 inline-flex items-center gap-1 text-xs font-semibold text-court-cream/60 transition-colors hover:text-ember-400"
            >
              View location <ArrowRight className="size-3" />
            </a>
          ) : (
            <p className="mt-0.5 text-xs text-court-cream/60">Venue details inside</p>
          )}
        </div>
      </div>

      <Button asChild variant={alreadyRegistered ? 'outline' : 'primary'} size="lg" className="w-full">
        <Link to={`/tournaments/${tournament.id}`}>
          {alreadyRegistered ? 'View tournament' : 'Register now'}
          <ArrowRight className="size-4 animate-nudge" />
        </Link>
      </Button>
    </Card>
  )
}

function UpcomingRow({ tournament }: { tournament: PublicTournamentSummary }) {
  const category = tournament.category ? categoryMeta[tournament.category] : null
  const day = tournament.tournament_date ? new Date(tournament.tournament_date) : null

  return (
    <Link
      to={`/tournaments/${tournament.id}`}
      className="group flex items-center gap-4 p-4 transition-colors hover:bg-white/5 active:bg-white/10"
    >
      {day && (
        <div className="flex shrink-0 flex-col items-center border-r border-white/10 pr-4 text-center">
          <p className="font-display text-2xl leading-none text-court-cream">{day.getDate()}</p>
          <p className="mt-0.5 font-mono text-[11px] uppercase tracking-wide text-court-cream/60">
            {day.toLocaleDateString('en-IN', { month: 'short' })}
          </p>
        </div>
      )}
      <div className="min-w-0 flex-1">
        <p className="font-mono text-[11px] uppercase tracking-[.14em] text-court-cream/60">
          {category ? category.label : 'Tournament'} · {formatLabel(tournament.format)}
        </p>
        <h3 className="mt-0.5 truncate font-display text-lg leading-none text-court-cream">{tournament.name}</h3>
        <p className="mt-1 truncate text-xs text-court-cream/60">
          {tournament.venue ?? 'Venue TBD'} · {tournament.players_count} player{tournament.players_count === 1 ? '' : 's'}
          {tournament.registration_status === 'CLOSED' && ' · Registration closed'}
        </p>
      </div>
      <ArrowRight className="size-4 shrink-0 text-ember-500 transition-transform group-hover:translate-x-0.5" />
    </Link>
  )
}

function formatLabel(format: string): string {
  if (format === 'KNOCKOUT') return 'Knockout'
  if (format === 'GROUP_KNOCKOUT') return 'Group + Knockout'
  if (format === 'SWISS_KNOCKOUT') return 'Swiss + Knockout'
  return format
    .toLowerCase()
    .split('_')
    .map((w) => w[0].toUpperCase() + w.slice(1))
    .join(' ')
}

function OnCourtCard({ tournament }: { tournament: PublicTournamentSummary }) {
  const courtQueues = tournament.court_queues ?? []
  const category = tournament.category ? categoryMeta[tournament.category] : null
  const { data: liveSnapshot } = useLiveTournamentSnapshot(tournament.id)

  const liveMatches = (liveSnapshot?.matches ?? []).filter((m) => m.status === 'IN_PROGRESS')
  const liveMatchIds = new Set(liveMatches.map((m) => m.id))

  // Sort queued courts so any match not yet covered by a live scoreboard (e.g. TEAM tie games
  // or while the snapshot is loading) shows IN_PROGRESS before SCHEDULED.
  const remainingQueues = courtQueues
    .filter((q) => q.matches[0] && !liveMatchIds.has(q.matches[0].id))
    .sort((a, b) => {
      const aLive = a.matches[0]?.status === 'IN_PROGRESS' ? 0 : 1
      const bLive = b.matches[0]?.status === 'IN_PROGRESS' ? 0 : 1
      return aLive - bLive
    })

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0">
          <h2 className="break-words font-display text-2xl leading-tight tracking-tight text-court-cream sm:text-3xl">
            {tournament.name}
          </h2>
          <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-court-cream/60">
            {category && (
              <span className="inline-flex items-center gap-1 font-semibold text-ember-400">
                <category.icon className="size-3.5" aria-hidden="true" />
                {category.label}
              </span>
            )}
            <span className="flex items-center gap-1">
              <MapPin className="size-3.5" aria-hidden="true" />
              {tournament.venue ?? 'Venue TBD'}
            </span>
            <span>{formatLabel(tournament.format)}</span>
          </div>
        </div>

        <Button
          asChild
          variant="primary"
          size="md"
          className="group w-fit shrink-0 shadow-[inset_0_1px_0_rgba(255,255,255,0.28),0_4px_16px_-2px_rgba(255,101,56,0.45)] transition-all hover:-translate-y-0.5 hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.35),0_8px_22px_-2px_rgba(255,101,56,0.6)] active:translate-y-0 active:scale-[0.97]"
        >
          <Link to={`/tournaments/${tournament.id}`}>
            <Play className="size-3.5 fill-current" aria-hidden="true" />
            Watch live
            <ArrowRight className="size-4 animate-nudge transition-transform duration-fast group-hover:translate-x-1" />
          </Link>
        </Button>
      </div>

      {tournament.champion_name && (
        <MedalPodium
          eyebrow={tournament.status === 'COMPLETED' ? 'Tournament complete' : 'Final decided'}
          champion={tournament.champion_name}
          runnerUp={tournament.runner_up_name}
          horizontal
          dark
        />
      )}

      {tournament.team_friendly_result && (
        <div>
          {tournament.team_friendly_result.winner ? (
            <MedalPodium
              eyebrow={tournament.status === 'COMPLETED' ? 'Tournament complete' : 'Final decided'}
              champion={`Team ${tournament.team_friendly_result.winner}`}
              runnerUp={`Team ${tournament.team_friendly_result.winner === 'A' ? 'B' : 'A'}`}
              horizontal
              dark
            />
          ) : (
            <p className="text-center font-sans text-sm font-semibold text-court-cream/60">
              It is a tie -- Team A and Team B finished level.
            </p>
          )}
        </div>
      )}

      <NextMatchBar tournamentId={tournament.id} />

      {(liveMatches.length > 0 || remainingQueues.length > 0) && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {liveMatches.map((m) => (
            <Link
              key={m.id}
              to={`/tournaments/${tournament.id}`}
              className="block rounded-2xl transition-transform hover:-translate-y-0.5 active:scale-[0.99]"
            >
              <LiveMatchCard
                match={m}
                bestOf={liveSnapshot?.best_of}
                className="h-full max-w-none transition-colors hover:border-white/25"
              />
            </Link>
          ))}
          {remainingQueues.map((q) => (
            <Link
              key={q.court_id}
              to={`/tournaments/${tournament.id}`}
              className="block rounded-2xl transition-transform hover:-translate-y-0.5 active:scale-[0.99]"
            >
              <CourtQueuePanel queue={q} />
            </Link>
          ))}
        </div>
      )}
    </div>
  )
}

function CourtQueuePanel({ queue }: { queue: PublicCourtQueue }) {
  const match = queue.matches[0]
  if (!match) return null
  const live = match.status === 'IN_PROGRESS'
  const p1 = sideName(match.player1_name, match.player1_is_placeholder)
  const p2 = sideName(match.player2_name, match.player2_is_placeholder)

  return (
    <Card className="h-full space-y-2 p-3 transition-colors hover:border-white/25 sm:p-3.5">
      <div className="flex items-center justify-between gap-2">
        {live ? (
          <Badge variant="live" pulse className="py-0.5">
            Live
          </Badge>
        ) : (
          <Badge variant="neutral" className="py-0.5">
            Next up
          </Badge>
        )}
        <div className="flex min-w-0 items-center gap-1.5 text-xs">
          <span className="truncate font-semibold text-court-cream">{queue.court_name}</span>
          {!live && match.scheduled_start_time && (
            <span className="shrink-0 text-court-cream/60">· {formatTime(match.scheduled_start_time)}</span>
          )}
        </div>
      </div>

      <div className="space-y-1 border-t border-white/10 pt-2">
        <p className="truncate text-sm font-semibold leading-tight text-court-cream">{p1}</p>
        <p className="truncate text-sm font-semibold leading-tight text-court-cream">{p2}</p>
        {match.round_label && (
          <p className="truncate pt-0.5 text-xs font-medium text-court-cream/60">{match.round_label}</p>
        )}
      </div>
    </Card>
  )
}

function sideName(name: string, isPlaceholder: boolean) {
  return isPlaceholder ? prettifyPlaceholderName(name) : name
}

function ArchiveHeading({ controls }: { controls?: React.ReactNode }) {
  return (
    <div className="mb-5 flex items-end justify-between gap-4">
      <div>
        <p className="mb-1 font-mono text-[11px] uppercase tracking-[.2em] text-ember-500">The archive</p>
        <h2 className="font-display text-2xl leading-none tracking-tight text-court-cream sm:text-3xl">Completed tournaments</h2>
      </div>
      <div className="flex shrink-0 items-center gap-3">
        {controls}
        <Link to="/tournaments" className="flex items-center gap-1 text-xs font-bold text-court-cream underline hover:text-ember-500">
          View all <ArrowRight className="size-3.5" />
        </Link>
      </div>
    </div>
  )
}
