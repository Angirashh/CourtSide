import { Link } from 'react-router-dom'
import { motion } from 'framer-motion'
import { CalendarClock, MapPin, Plus, Swords, Trophy } from 'lucide-react'
import { useTournaments } from '@/hooks/use-tournaments'
import { Card, CardContent } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/empty-state'
import { ErrorState } from '@/components/ui/error-state'
import { Skeleton, SkeletonCircle } from '@/components/ui/skeleton'
import { TournamentStatusBadge } from '@/components/ui/status-badge'
import { formatLabel, formatPlainDate } from '@/lib/utils'
import type { Tournament } from '@/types/api'

export function DashboardPage() {
  const { data: tournaments, isLoading, isError, refetch } = useTournaments()

  return (
    <div className="space-y-7">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="font-display text-2xl tracking-tight text-court-cream sm:text-3xl">Your tournaments</h1>
          <p className="mt-1 text-sm text-court-cream/60">Every bracket, every route, one place to run it from.</p>
        </div>
        <Button asChild size="lg">
          <Link to="/organiser/new">
            <Plus className="size-4" />
            New tournament
          </Link>
        </Button>
      </div>

      {isLoading ? (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 3 }).map((_, i) => (
            <TournamentCardSkeleton key={i} />
          ))}
        </div>
      ) : isError && !tournaments ? (
        <ErrorState
          title="Couldn't load your tournaments"
          description="Check your connection and try again."
          onRetry={() => refetch()}
        />
      ) : !tournaments?.length ? (
        <EmptyState
          icon={Trophy}
          title="No tournaments yet"
          description="Create your first tournament to start building the roster, generating a schedule, and running it live."
          action={
            <Button asChild>
              <Link to="/organiser/new">
                <Plus className="size-4" />
                Create tournament
              </Link>
            </Button>
          }
        />
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {tournaments.map((t, i) => (
            <TournamentCard key={t.id} tournament={t} index={i} />
          ))}
        </div>
      )}
    </div>
  )
}

function TournamentCardSkeleton() {
  return (
    <Card className="h-44">
      <CardContent className="flex h-full flex-col gap-4 pt-5">
        <div className="flex items-start justify-between gap-2">
          <SkeletonCircle className="size-10" />
          <Skeleton className="h-5 w-16 rounded-full" />
        </div>
        <div className="space-y-1.5">
          <Skeleton className="h-5 w-3/4" />
          <Skeleton className="h-3 w-1/3" />
        </div>
        <div className="mt-auto flex flex-col gap-2 border-t border-white/10 pt-3">
          <Skeleton className="h-3 w-1/2" />
          <Skeleton className="h-3 w-1/3" />
        </div>
      </CardContent>
    </Card>
  )
}

function TournamentCard({ tournament, index }: { tournament: Tournament; index: number }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.35, delay: Math.min(index * 0.05, 0.3), ease: [0.16, 1, 0.3, 1] }}
    >
      <Link to={`/organiser/${tournament.id}`} className="group block h-full active:scale-[0.98]">
        <Card className="h-full transition-[transform,box-shadow,border-color] duration-base group-hover:-translate-y-1 group-hover:shadow-lg group-hover:shadow-navy-900/10 group-hover:border-ember-300/60">
          <CardContent className="flex h-full flex-col gap-4 pt-5">
            <div className="flex items-start justify-between gap-2">
              <div className="flex size-10 items-center justify-center rounded-xl bg-navy-900 text-ember-400">
                <Swords className="size-5" />
              </div>
              <TournamentStatusBadge status={tournament.status} />
            </div>
            <div>
              <h2 className="font-display text-lg leading-snug text-court-cream group-hover:text-ember-500 transition-colors">
                {tournament.name}
              </h2>
              <p className="mt-0.5 text-xs font-semibold uppercase tracking-wide text-court-cream/60">
                {formatLabel(tournament.format)}
              </p>
            </div>
            <div className="mt-auto flex flex-col gap-1.5 border-t border-white/10 pt-3 text-xs text-court-cream/60">
              <div className="flex items-center gap-1.5">
                <MapPin className="size-3.5" aria-hidden="true" />
                {tournament.venue ?? 'Venue TBD'}
              </div>
              <div className="flex items-center gap-1.5">
                <CalendarClock className="size-3.5" aria-hidden="true" />
                {tournament.tournament_date ? formatPlainDate(tournament.tournament_date) : 'Date TBD'}
              </div>
            </div>
          </CardContent>
        </Card>
      </Link>
    </motion.div>
  )
}
