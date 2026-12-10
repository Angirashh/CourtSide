import { useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { ChevronLeft, Swords, WifiOff } from 'lucide-react'
import { toast } from 'sonner'
import {
  useCompleteLiveMatchGame,
  useLiveMatch,
  useNoResultLiveMatch,
  useWalkoverLiveMatch,
} from '@/hooks/use-live-matches'
import { useLiveMatchTapper } from '@/hooks/use-live-match-tapper'
import { useOutboxFlush } from '@/hooks/use-outbox-flush'
import { useOnlineStatus } from '@/hooks/use-online-status'
import { useTournament } from '@/hooks/use-tournaments'
import { useAuthStore } from '@/stores/auth-store'
import { InitialsAvatar } from '@/components/ui/avatar'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { ConfirmDialog } from '@/components/ui/confirm-dialog'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { ErrorState } from '@/components/ui/error-state'
import { Skeleton, SkeletonCircle } from '@/components/ui/skeleton'
import { extractErrorMessage } from '@/lib/api/client'
import { validateGameScore } from '@/lib/live-scoring-rules'
import { cn } from '@/lib/utils'
import type { LiveMatchState } from '@/types/api'

// Phase 2.2.2 built the point-by-point tapper's static shape, and Phase 2.2.3 wired the real
// point-tapping interaction. Phase 2.2.4 (this file now) adds the durable, confirmation-gated
// actions that end a game or the match: "End game" (client-side legality pre-check against
// the tournament's own scoring config, mirroring the backend's own check), "Walkover", and
// "No result" (organiser-only -- the live engine's own route requires it, tighter than the
// old one-shot flow's operator-or-organiser rule). Unlike point taps, these are disabled with
// a reason while offline: architecture.md S:6.3 only asks for *point-tapping* to stay live
// offline, not actions whose success can't be confirmed without a connection.

// The existing subordinate-link convention elsewhere in the operator UI (operator-matches-
// page.tsx's own "No result" link) has no focus-visible ring; added here anyway rather than
// copied as-is, matching this project's own practice of not propagating a known gap into new
// code (see 2.2.2's note on the back button) -- rounded so the ring traces the text, not a
// sharp box around it.
const SECONDARY_ACTION_CLASS =
  'rounded text-center text-xs font-medium text-court-cream/60 transition-colors hover:text-court-cream/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/40 focus-visible:ring-offset-2 focus-visible:ring-offset-ink disabled:pointer-events-none disabled:opacity-50'

const statusConfig: Record<string, { label: string; variant: 'neutral' | 'warning' | 'live' | 'success' }> = {
  PENDING: { label: 'Not ready', variant: 'neutral' },
  SCHEDULED: { label: 'Not started', variant: 'warning' },
  IN_PROGRESS: { label: 'On court', variant: 'live' },
  COMPLETED: { label: 'Completed', variant: 'success' },
}

function LiveStatusBadge({ status }: { status: string }) {
  const cfg = statusConfig[status] ?? { label: status, variant: 'neutral' as const }
  return (
    <Badge variant={cfg.variant} pulse={status === 'IN_PROGRESS'}>
      {cfg.label}
    </Badge>
  )
}

function ScoreTile({ value, active }: { value: number; active: boolean }) {
  return (
    <div
      className={cn(
        'flex h-20 w-20 shrink-0 items-center justify-center rounded-2xl border text-4xl font-display tabular-nums sm:h-24 sm:w-24 sm:text-5xl',
        active ? 'border-white/20 bg-ink-card text-court-cream' : 'border-white/10 bg-ink-card text-court-cream/70'
      )}
    >
      {value}
    </div>
  )
}

function CompletedGamesRow({ games }: { games: LiveMatchState['games'] }) {
  if (games.length === 0) return null
  return (
    <div className="flex flex-wrap gap-2">
      {games.map((game) => (
        <div
          key={game.g}
          className="flex items-center gap-1.5 rounded-full border border-white/10 bg-white/5 px-3 py-1.5 text-xs font-semibold tabular-nums text-court-cream/70"
        >
          <span className={cn(game.winner === 1 && 'text-court-cream')}>{game.s1}</span>
          <span className="text-court-cream/60">-</span>
          <span className={cn(game.winner === 2 && 'text-court-cream')}>{game.s2}</span>
        </div>
      ))}
    </div>
  )
}

function TapZone({ label, value, onTap }: { label: string; value: number; onTap: () => void }) {
  return (
    <button
      type="button"
      onClick={onTap}
      // min-w-0 is load-bearing here: without it, a flex child's default min-width:auto stops
      // the label below from truncating, which grows this whole button past its flex-1 share
      // and overflows the row instead of just ellipsizing the name.
      className="flex h-32 min-w-0 flex-1 flex-col items-center justify-center gap-1 rounded-2xl border border-white/10 bg-ink-card shadow-md transition-transform active:scale-[0.98] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/40 focus-visible:ring-offset-2 focus-visible:ring-offset-ink sm:h-40"
      aria-label={`Add a point for ${label}`}
    >
      <span className="text-5xl font-display tabular-nums text-court-cream sm:text-6xl">{value}</span>
      <span className="w-full truncate px-2 text-center text-xs font-semibold uppercase tracking-wide text-court-cream/60">
        {label}
      </span>
    </button>
  )
}

function LiveScoringSkeleton() {
  return (
    <div className="space-y-5">
      <div className="flex items-center gap-2">
        <Skeleton className="size-9 rounded-full" />
        <Skeleton className="h-5 w-32" />
      </div>
      <Card className="p-5">
        <div className="flex items-start justify-center gap-3 sm:gap-6">
          <div className="flex flex-1 flex-col items-center gap-2">
            <SkeletonCircle className="size-11" />
            <Skeleton className="h-4 w-20" />
            <Skeleton className="h-20 w-20 rounded-2xl sm:h-24 sm:w-24" />
          </div>
          <Skeleton className="mt-9 h-5 w-4 shrink-0" />
          <div className="flex flex-1 flex-col items-center gap-2">
            <SkeletonCircle className="size-11" />
            <Skeleton className="h-4 w-20" />
            <Skeleton className="h-20 w-20 rounded-2xl sm:h-24 sm:w-24" />
          </div>
        </div>
      </Card>
      <div className="flex gap-3">
        <Skeleton className="h-32 flex-1 rounded-2xl sm:h-40" />
        <Skeleton className="h-32 flex-1 rounded-2xl sm:h-40" />
      </div>
    </div>
  )
}

export function LiveScoringPage() {
  const { id: routeTournamentId, matchId } = useParams<{ id?: string; matchId: string }>()
  const navigate = useNavigate()
  const scopedTournamentId = useAuthStore((s) => s.tournamentId)
  const user = useAuthStore((s) => s.user)
  const tournamentId = routeTournamentId ?? scopedTournamentId ?? undefined
  const { data: match, isLoading, isError, error, refetch } = useLiveMatch(matchId)
  const { data: tournament } = useTournament(tournamentId)
  const tapper = useLiveMatchTapper(matchId, match)
  useOutboxFlush()
  const online = useOnlineStatus()
  const offline = !online
  const isOrganiser = user?.role === 'ORGANISER'

  const completeGame = useCompleteLiveMatchGame(tournamentId ?? '')
  const walkover = useWalkoverLiveMatch(tournamentId ?? '')
  const noResult = useNoResultLiveMatch(tournamentId ?? '')

  const [endGameOpen, setEndGameOpen] = useState(false)
  const [walkoverOpen, setWalkoverOpen] = useState(false)
  const [noResultOpen, setNoResultOpen] = useState(false)
  const [pendingWalkoverSide, setPendingWalkoverSide] = useState<1 | 2 | null>(null)

  if (isLoading) return <LiveScoringSkeleton />

  if (isError || !match) {
    return (
      <ErrorState
        title="Couldn't load this match"
        description={error ? extractErrorMessage(error) : 'Check your connection and try again.'}
        onRetry={() => refetch()}
      />
    )
  }

  const inProgress = match.status === 'IN_PROGRESS'
  const isCompleted = match.status === 'COMPLETED'
  // Falls back to the plain query data for the one render that can land between `match`
  // becoming available and the tapper's own sync effect running -- never shows a blank tile.
  const tapState = tapper.state ?? { game_no: match.game_no, s1: match.s1, s2: match.s2, seq: match.seq }

  const legality = tournament
    ? validateGameScore(tapState.s1, tapState.s2, tournament.scoring)
    : { ok: false as const, reason: 'Loading match settings…' }
  const endGameReason = offline ? "You're offline — reconnect to end this game." : !legality.ok ? legality.reason : null

  function handleEndGame() {
    if (!matchId) return
    completeGame.mutate(
      { matchId, gameNo: tapState.game_no, payload: { seq: tapState.seq + 1, s1: tapState.s1, s2: tapState.s2 } },
      {
        onSuccess: (res) => {
          setEndGameOpen(false)
          if (res.accepted) {
            toast.success(`Game ${tapState.game_no} recorded.`)
          } else {
            toast.error("Something else updated this match just now — showing the latest state.")
          }
        },
        onError: (err) => toast.error(extractErrorMessage(err)),
      }
    )
  }

  function handleWalkover(side: 1 | 2) {
    if (!matchId) return
    setPendingWalkoverSide(side)
    walkover.mutate(
      { matchId, payload: { winner_side: side } },
      {
        onSuccess: () => {
          toast.success('Match recorded as a walkover.')
          setWalkoverOpen(false)
          setPendingWalkoverSide(null)
        },
        onError: (err) => {
          toast.error(extractErrorMessage(err))
          setPendingWalkoverSide(null)
        },
      }
    )
  }

  function handleNoResult() {
    if (!matchId) return
    noResult.mutate(matchId, {
      onSuccess: () => {
        toast.success('Match marked as no result.')
        setNoResultOpen(false)
      },
      onError: (err) => toast.error(extractErrorMessage(err)),
    })
  }

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between gap-2">
        <button
          type="button"
          onClick={() => navigate(-1)}
          className="flex size-11 items-center justify-center rounded-full bg-white/10 text-court-cream active:scale-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/40 focus-visible:ring-offset-2 focus-visible:ring-offset-ink"
          aria-label="Back"
        >
          <ChevronLeft className="size-5" />
        </button>
        <div className="flex items-center gap-2">
          {match.court && <span className="text-xs font-semibold text-court-cream/60">{match.court}</span>}
          <LiveStatusBadge status={match.status} />
        </div>
      </div>

      <Card className="p-4 sm:p-5">
        <div className="mb-3 flex items-center justify-center gap-1.5 text-[11px] font-semibold uppercase tracking-[.16em] text-court-cream/60">
          <Swords className="size-3" aria-hidden="true" />
          Game {tapState.game_no}
        </div>
        <div className="flex items-start justify-center gap-3 sm:gap-6">
          <div className="flex min-w-0 flex-1 flex-col items-center gap-2">
            <InitialsAvatar name={match.side1} seed={`${match.id}-side1`} />
            <span className="w-full truncate text-center text-sm font-semibold text-court-cream">{match.side1}</span>
            <ScoreTile value={tapState.s1} active={inProgress} />
          </div>
          <span className="mt-9 shrink-0 text-sm font-bold text-court-cream/60">–</span>
          <div className="flex min-w-0 flex-1 flex-col items-center gap-2">
            <InitialsAvatar name={match.side2} seed={`${match.id}-side2`} />
            <span className="w-full truncate text-center text-sm font-semibold text-court-cream">{match.side2}</span>
            <ScoreTile value={tapState.s2} active={inProgress} />
          </div>
        </div>
      </Card>

      <CompletedGamesRow games={match.games} />

      {inProgress ? (
        <>
          <div className="flex gap-3">
            <TapZone label={match.side1} value={tapState.s1} onTap={() => tapper.tap(1)} />
            <TapZone label={match.side2} value={tapState.s2} onTap={() => tapper.tap(2)} />
          </div>

          <div className="space-y-2">
            <ConfirmDialog
              open={endGameOpen}
              onOpenChange={setEndGameOpen}
              trigger={
                <Button variant="primary" size="lg" className="w-full" disabled={!legality.ok || offline}>
                  End game {tapState.s1}–{tapState.s2}
                </Button>
              }
              title="End this game?"
              description={`Game ${tapState.game_no} will be recorded as ${match.side1} ${tapState.s1} – ${match.side2} ${tapState.s2}.`}
              confirmLabel="End game"
              variant="primary"
              pending={completeGame.isPending}
              onConfirm={handleEndGame}
            />
            {endGameReason && <p className="text-center text-xs font-semibold text-court-cream/60">{endGameReason}</p>}
          </div>
        </>
      ) : (
        <Card className="flex flex-col items-center gap-1 px-6 py-10 text-center">
          <p className="font-display text-base text-court-cream">
            {isCompleted ? 'This match has finished.' : 'This match hasn’t started yet.'}
          </p>
          <p className="max-w-sm text-sm text-court-cream/60">
            {isCompleted
              ? 'Final scores are shown above.'
              : 'Start it from the matches list before scoring points here.'}
          </p>
        </Card>
      )}

      {!isCompleted && (
        <div className="flex flex-col items-center gap-2 pt-1">
          {offline && (
            <p className="flex items-center gap-1.5 text-xs font-semibold text-warning">
              <WifiOff className="size-3.5 shrink-0" aria-hidden="true" />
              You&apos;re offline — reconnect to call a walkover or mark no result.
            </p>
          )}

          <div className="flex items-center justify-center gap-6">
            <Dialog open={walkoverOpen} onOpenChange={setWalkoverOpen}>
              <DialogTrigger asChild>
                <button type="button" disabled={offline} className={SECONDARY_ACTION_CLASS}>
                  Player can&apos;t continue? <span className="underline underline-offset-2">Call a walkover</span>
                </button>
              </DialogTrigger>
              <DialogContent>
                <DialogHeader>
                  <DialogTitle>Who wins by walkover?</DialogTitle>
                  <DialogDescription>
                    The match ends immediately with this side credited as the winner. This can&apos;t be undone.
                  </DialogDescription>
                </DialogHeader>
                <div className="flex flex-col gap-2">
                  <Button
                    variant="outline"
                    size="lg"
                    className="w-full"
                    loading={walkover.isPending && pendingWalkoverSide === 1}
                    disabled={walkover.isPending}
                    onClick={() => handleWalkover(1)}
                  >
                    {match.side1} wins
                  </Button>
                  <Button
                    variant="outline"
                    size="lg"
                    className="w-full"
                    loading={walkover.isPending && pendingWalkoverSide === 2}
                    disabled={walkover.isPending}
                    onClick={() => handleWalkover(2)}
                  >
                    {match.side2} wins
                  </Button>
                </div>
                <DialogFooter>
                  <Button variant="ghost" onClick={() => setWalkoverOpen(false)}>
                    Cancel
                  </Button>
                </DialogFooter>
              </DialogContent>
            </Dialog>

            {isOrganiser && (
              <ConfirmDialog
                open={noResultOpen}
                onOpenChange={setNoResultOpen}
                trigger={
                  <button type="button" disabled={offline} className={SECONDARY_ACTION_CLASS}>
                    Can&apos;t be played? <span className="underline underline-offset-2">Mark no result</span>
                  </button>
                }
                title="Mark as no result?"
                description="Use this when the match will never be played or finished. It closes out the match with no winner, and it won't count toward either side's record. This can't be undone."
                confirmLabel="Mark no result"
                variant="danger"
                pending={noResult.isPending}
                onConfirm={handleNoResult}
              />
            )}
          </div>
        </div>
      )}
    </div>
  )
}
