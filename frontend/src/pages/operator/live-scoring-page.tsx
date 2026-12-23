import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { ArrowLeftRight, ChevronLeft, Minus, Swords, WifiOff } from 'lucide-react'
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
import { ScoreDialog } from '@/components/tournament/score-dialog'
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

function SetScoreboardCard({
  match,
  s1,
  s2,
  side1Seed,
  side2Seed,
  activeSet,
  bestOf,
  inProgress,
}: {
  match: LiveMatchState
  s1: number
  s2: number
  side1Seed: string
  side2Seed: string
  activeSet: number
  bestOf: number
  inProgress: boolean
}) {
  const multiSet = bestOf > 1
  const toWin = Math.ceil(bestOf / 2)
  const leading: 1 | 2 | null = !inProgress || s1 === s2 ? null : s1 > s2 ? 1 : 2

  const rows = [
    { side: 1 as const, name: match.side1, seed: side1Seed, liveScore: s1 },
    { side: 2 as const, name: match.side2, seed: side2Seed, liveScore: s2 },
  ]

  return (
    <Card className="space-y-2 p-3 sm:p-3.5">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[.16em] text-court-cream/60">
          <Swords className="size-3 text-ember-500" aria-hidden="true" />
          {multiSet ? `Set ${activeSet} of ${bestOf}` : '1-set match'}
        </div>
        <span className="text-xs font-medium text-court-cream/60">{multiSet ? `Best of ${bestOf}` : 'Single set'}</span>
      </div>

      <div className="space-y-1.5 overflow-x-auto border-t border-white/10 pt-2">
        {multiSet && (
          <div className="flex items-center gap-2.5">
            <div className="min-w-0 flex-1" />
            <div className="flex shrink-0 items-center gap-1">
              {Array.from({ length: bestOf }).map((_, i) => {
                const setNo = i + 1
                const active = setNo === activeSet
                return (
                  <div
                    key={setNo}
                    className={cn(
                      'flex h-4 shrink-0 items-center justify-center text-[11px] font-semibold uppercase leading-none tracking-wide',
                      active ? 'w-11 text-ember-500' : 'w-8 text-court-cream/60'
                    )}
                  >
                    S{setNo}
                  </div>
                )
              })}
            </div>
          </div>
        )}

        {rows.map(({ side, name, seed, liveScore }) => {
          const wonBy = match.games.filter((g) => g.winner === side).length
          return (
            <div key={side} className="flex items-center gap-2.5">
              <div className="flex min-w-0 flex-1 items-center gap-2">
                <InitialsAvatar name={name} seed={seed} size="sm" variant="mono" />
                <span className="min-w-0 flex-1 truncate text-sm font-semibold text-court-cream">{name}</span>
                {multiSet && (
                  <div className="flex shrink-0 items-center gap-1" aria-hidden="true">
                    {Array.from({ length: toWin }).map((_, i) => (
                      <span key={i} className={cn('size-1.5 rounded-full', i < wonBy ? 'bg-ember-500' : 'bg-white/15')} />
                    ))}
                  </div>
                )}
              </div>
              <div className="flex shrink-0 items-center gap-1">
                {multiSet ? (
                  Array.from({ length: bestOf }).map((_, i) => {
                    const setNo = i + 1
                    const completed = match.games.find((g) => g.g === setNo)
                    if (completed) {
                      const val = side === 1 ? completed.s1 : completed.s2
                      return (
                        <div
                          key={setNo}
                          className={cn(
                            'flex h-8 w-8 shrink-0 items-center justify-center text-sm font-semibold tabular-nums',
                            completed.winner === side ? 'text-court-cream' : 'text-court-cream/60'
                          )}
                        >
                          {val}
                        </div>
                      )
                    }
                    if (setNo === activeSet) {
                      return (
                        <div
                          key={setNo}
                          className={cn(
                            'flex h-8 w-11 shrink-0 items-center justify-center rounded-lg border bg-ink-deep text-sm font-display tabular-nums',
                            leading === side ? 'border-ember-500 text-court-cream' : 'border-white/15 text-court-cream/70'
                          )}
                        >
                          {liveScore}
                        </div>
                      )
                    }
                    return (
                      <div key={setNo} className="flex h-8 w-8 shrink-0 items-center justify-center text-sm text-court-cream/60" aria-hidden="true">
                        –
                      </div>
                    )
                  })
                ) : (
                  <div
                    className={cn(
                      'flex h-8 w-11 shrink-0 items-center justify-center rounded-lg border bg-ink-deep text-sm font-display tabular-nums',
                      leading === side ? 'border-ember-500 text-court-cream' : 'border-white/15 text-court-cream/70'
                    )}
                  >
                    {liveScore}
                  </div>
                )}
              </div>
            </div>
          )
        })}
      </div>
    </Card>
  )
}

function TapZone({
  label,
  value,
  leading,
  positionHint,
  onTap,
}: {
  label: string
  value: number
  leading: boolean
  positionHint: 'Left' | 'Right'
  onTap: () => void
}) {
  return (
    <button
      type="button"
      onClick={onTap}
      // min-w-0 is load-bearing here: without it, a flex child's default min-width:auto stops
      // the label below from truncating, which grows this whole button past its flex-1 share
      // and overflows the row instead of just ellipsizing the name.
      className={cn(
        'relative flex h-32 min-w-0 flex-1 flex-col items-center justify-center gap-1 rounded-2xl border bg-ink-card px-2 shadow-md transition active:scale-[0.98] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/40 focus-visible:ring-offset-2 focus-visible:ring-offset-ink sm:h-36',
        leading ? 'border-ember-500/70' : 'border-white/10'
      )}
      aria-label={`Add a point for ${label}`}
    >
      <span className="absolute left-3 top-2.5 text-[11px] font-semibold uppercase tracking-wide text-court-cream/60">
        {positionHint}
      </span>
      <span className="absolute right-3 top-2.5 text-[11px] font-semibold text-ember-400">+1</span>
      <span className="text-5xl font-display tabular-nums text-court-cream sm:text-6xl">{value}</span>
      <span className="w-full truncate px-1 text-center text-xs font-semibold text-court-cream/70">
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
  const tapper = useLiveMatchTapper(matchId, match, { cap: tournament?.scoring?.cap })
  useOutboxFlush()
  const online = useOnlineStatus()
  const offline = !online
  const isOrganiser = user?.role === 'ORGANISER'

  // Operator-local court orientation (matches where players stand on court from the
  // umpire's chair). Persisted per match in sessionStorage so refreshes keep the layout.
  const swapStorageKey = matchId ? `courtside:tapper-swapped:${matchId}` : null
  const [swapped, setSwapped] = useState<boolean>(() => {
    if (!swapStorageKey) return false
    try {
      return sessionStorage.getItem(swapStorageKey) === '1'
    } catch {
      return false
    }
  })

  useEffect(() => {
    if (!swapStorageKey) return
    try {
      setSwapped(sessionStorage.getItem(swapStorageKey) === '1')
    } catch {
      setSwapped(false)
    }
  }, [swapStorageKey])

  function toggleSwapped() {
    setSwapped((prev) => {
      const next = !prev
      if (swapStorageKey) {
        try {
          sessionStorage.setItem(swapStorageKey, next ? '1' : '0')
        } catch {
          // Ignore storage errors (private browsing / full quota).
        }
      }
      return next
    })
  }

  const completeGame = useCompleteLiveMatchGame(tournamentId ?? '')
  const walkover = useWalkoverLiveMatch(tournamentId ?? '')
  const noResult = useNoResultLiveMatch(tournamentId ?? '')

  const [endGameOpen, setEndGameOpen] = useState(false)
  const [enterResultOpen, setEnterResultOpen] = useState(false)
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
  const bestOf = tournament?.scoring?.best_of ?? 3
  const multiSet = bestOf > 1
  const activeSet = Math.min(bestOf, Math.max(tapState.game_no, match.games.length + 1))
  const tournamentMatch = tournament?.matches.find((m) => m.id === match.id)
  const playersById = new Map((tournament?.players ?? []).map((p) => [p.id, p]))
  const side1Seed = tournamentMatch?.player1_id ?? match.side1
  const side2Seed = tournamentMatch?.player2_id ?? match.side2

  const leftSide = swapped
    ? { side: 2 as const, name: match.side2, score: tapState.s2 }
    : { side: 1 as const, name: match.side1, score: tapState.s1 }
  const rightSide = swapped
    ? { side: 1 as const, name: match.side1, score: tapState.s1 }
    : { side: 2 as const, name: match.side2, score: tapState.s2 }
  const leadingSide: 1 | 2 | null = tapState.s1 === tapState.s2 ? null : tapState.s1 > tapState.s2 ? 1 : 2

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

      <SetScoreboardCard
        match={match}
        s1={tapState.s1}
        s2={tapState.s2}
        side1Seed={side1Seed}
        side2Seed={side2Seed}
        activeSet={activeSet}
        bestOf={bestOf}
        inProgress={inProgress}
      />

      {inProgress ? (
        <>
          <div className="space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-court-cream/60">
                Tap card to add point
              </span>
              <button
                type="button"
                onClick={toggleSwapped}
                aria-pressed={swapped}
                className={cn(
                  'inline-flex h-11 items-center gap-1.5 rounded-full border px-3.5 text-xs font-semibold transition active:scale-[0.98]',
                  swapped
                    ? 'border-ember-500/50 bg-ember-500/15 text-ember-400'
                    : 'border-white/15 bg-ink-card text-court-cream/70 hover:text-court-cream'
                )}
              >
                <ArrowLeftRight className="size-3.5" aria-hidden="true" />
                Swap sides
              </button>
            </div>

            <div className="flex gap-3">
              <TapZone
                label={leftSide.name}
                value={leftSide.score}
                leading={leadingSide === leftSide.side}
                positionHint="Left"
                onTap={() => tapper.tap(leftSide.side)}
              />
              <TapZone
                label={rightSide.name}
                value={rightSide.score}
                leading={leadingSide === rightSide.side}
                positionHint="Right"
                onTap={() => tapper.tap(rightSide.side)}
              />
            </div>

            <div className="flex gap-3">
              <button
                type="button"
                disabled={leftSide.score === 0}
                onClick={() => tapper.adjust(leftSide.side, -1)}
                aria-label={`Subtract a point from ${leftSide.name}`}
                className="flex h-11 min-w-0 flex-1 items-center justify-center gap-1.5 rounded-xl border border-white/15 bg-ink-card px-2 text-xs font-semibold text-court-cream/70 transition hover:border-white/25 hover:text-court-cream active:scale-[0.98] disabled:pointer-events-none disabled:opacity-40"
              >
                <Minus className="size-3.5 shrink-0" aria-hidden="true" />
                <span className="truncate">1 pt · {leftSide.name}</span>
              </button>
              <button
                type="button"
                disabled={rightSide.score === 0}
                onClick={() => tapper.adjust(rightSide.side, -1)}
                aria-label={`Subtract a point from ${rightSide.name}`}
                className="flex h-11 min-w-0 flex-1 items-center justify-center gap-1.5 rounded-xl border border-white/15 bg-ink-card px-2 text-xs font-semibold text-court-cream/70 transition hover:border-white/25 hover:text-court-cream active:scale-[0.98] disabled:pointer-events-none disabled:opacity-40"
              >
                <Minus className="size-3.5 shrink-0" aria-hidden="true" />
                <span className="truncate">1 pt · {rightSide.name}</span>
              </button>
            </div>
          </div>

          <div className="space-y-2">
            <ConfirmDialog
              open={endGameOpen}
              onOpenChange={setEndGameOpen}
              trigger={
                <Button variant="primary" size="lg" className="w-full" disabled={!legality.ok || offline}>
                  End {multiSet ? `set ${tapState.game_no}` : 'game'} ({leftSide.score}–{rightSide.score})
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

          <div className="flex flex-wrap items-center justify-center gap-x-5 gap-y-2">
            {tournament && tournamentMatch && (
              <button
                type="button"
                disabled={offline}
                className={SECONDARY_ACTION_CLASS}
                onClick={() => setEnterResultOpen(true)}
              >
                Already played? <span className="underline underline-offset-2">Enter result</span>
              </button>
            )}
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
      {!isCompleted && tournament && tournamentMatch && (
        <ScoreDialog
          key={tournamentMatch.id}
          tournamentId={tournament.id}
          scoring={tournament.scoring}
          match={tournamentMatch}
          playersById={playersById}
          open={enterResultOpen}
          onOpenChange={setEnterResultOpen}
        />
      )}
    </div>
  )
}
