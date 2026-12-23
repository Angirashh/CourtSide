import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import { Check, Plus, Trophy, WifiOff, X } from 'lucide-react'
import { InitialsAvatar } from '@/components/ui/avatar'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { useOnlineStatus } from '@/hooks/use-online-status'
import { useCorrectScore, useSubmitScore } from '@/hooks/use-matches'
import { useSubmitTeamGameScore } from '@/hooks/use-team-ties'
import { extractErrorMessage } from '@/lib/api/client'
import { cn, playerLabel } from '@/lib/utils'
import type { Match, Player, ScoringConfig, TeamTieGame } from '@/types/api'

type SetDraft = { p1: number | ''; p2: number | '' }

const DEFAULT_SCORING: ScoringConfig = {
  points_to_win: 21,
  win_by: 2,
  cap: 30,
  best_of: 3,
}

function buildInitialSets(
  bestOf: number,
  existingScores?: { p1: number; p2: number }[] | null
): SetDraft[] {
  const initialCount = Math.max(1, Math.ceil(bestOf / 2))
  if (existingScores && existingScores.length > 0) {
    const prefilled: SetDraft[] = existingScores.slice(0, bestOf).map((s) => ({ p1: s.p1, p2: s.p2 }))
    while (prefilled.length < initialCount) {
      prefilled.push({ p1: '', p2: '' })
    }
    return prefilled
  }
  return Array.from({ length: initialCount }, () => ({ p1: '', p2: '' }))
}

export function ScoreDialog({
  tournamentId,
  scoring,
  match,
  teamGame,
  teamNames,
  teamIds,
  playersById,
  open,
  onOpenChange,
  onSubmitStart,
  onSubmitted,
  onSubmitError,
  correcting = false,
}: {
  tournamentId: string
  scoring?: ScoringConfig | null
  match?: Match
  teamGame?: TeamTieGame
  teamNames?: [string, string]
  teamIds?: [string, string]
  playersById: Map<string, Player>
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Fires the instant a valid submission is confirmed, before the dialog closes and before the
      mutation resolves -- lets the caller show a loading placeholder for this match/game while
      the request (and bracket/standings progression) runs in the background. */
  onSubmitStart?: () => void
  onSubmitted?: () => void
  /** The background submission failed after the dialog already closed -- lets the caller clear
      any loading placeholder it showed from onSubmitStart, since the card won't be updating. */
  onSubmitError?: () => void
  /** Fixing a mis-entered score on an already-completed match -- the winner is locked to
      whatever's already recorded, since it may have already advanced into a bracket or
      Swiss pairing. Match-only (not offered for team games). */
  correcting?: boolean
}) {
  const rules = scoring ?? DEFAULT_SCORING
  const bestOf = Math.max(1, rules.best_of || 3)
  const cap = Math.max(rules.cap || 30, rules.points_to_win || 21)

  const lockedWinnerId = correcting ? match?.winner_id ?? null : null
  const [sets, setSets] = useState<SetDraft[]>(() => buildInitialSets(bestOf, match?.scores))

  useEffect(() => {
    if (open) {
      setSets(buildInitialSets(bestOf, match?.scores))
    }
  }, [open, bestOf, match?.id, match?.scores])

  const submit = useSubmitScore(tournamentId)
  const correct = useCorrectScore(tournamentId)
  const submitTeam = useSubmitTeamGameScore(tournamentId)
  const online = useOnlineStatus()

  const p1Id = match?.player1_id ?? teamIds?.[0] ?? ''
  const p2Id = match?.player2_id ?? teamIds?.[1] ?? ''
  const p1Label = match ? playerLabel(match.player1_id, playersById) : teamNames?.[0] ?? 'Team 1'
  const p2Label = match ? playerLabel(match.player2_id, playersById) : teamNames?.[1] ?? 'Team 2'

  const hasIncompleteSet = sets.some((s) => s.p1 === '' || s.p2 === '' || (s.p1 === 0 && s.p2 === 0))
  const hasTiedSet = sets.some((s) => s.p1 !== '' && s.p2 !== '' && s.p1 === s.p2)

  const p1Sets = sets.filter((s) => s.p1 !== '' && s.p2 !== '' && s.p1 > s.p2).length
  const p2Sets = sets.filter((s) => s.p1 !== '' && s.p2 !== '' && s.p2 > s.p1).length
  const scoreWinnerId = p1Sets > p2Sets ? p1Id : p2Sets > p1Sets ? p2Id : null
  const winnerMismatch = !!lockedWinnerId && !!scoreWinnerId && scoreWinnerId !== lockedWinnerId
  const winnerId = lockedWinnerId ?? scoreWinnerId
  const winnerName = winnerId === p1Id ? p1Label : winnerId === p2Id ? p2Label : null

  const canSubmit = !hasIncompleteSet && !hasTiedSet && !!scoreWinnerId && !winnerMismatch

  let statusHint: string | null = null
  if (hasIncompleteSet) {
    statusHint = 'Enter scores for every set, or remove unused sets.'
  } else if (hasTiedSet) {
    statusHint = "A set can't end in a tie."
  } else if (!scoreWinnerId) {
    statusHint = `Sets are tied ${p1Sets}–${p2Sets} — add another set to decide a winner.`
  } else if (winnerMismatch && winnerName) {
    statusHint = `Winner is locked to ${winnerName} — adjust the sets so ${winnerName} wins more sets.`
  }

  function updateSet(idx: number, key: keyof SetDraft, raw: string) {
    if (raw === '') {
      setSets((prev) => prev.map((s, i) => (i === idx ? { ...s, [key]: '' } : s)))
      return
    }
    const parsed = Number(raw)
    if (Number.isNaN(parsed)) return
    const clamped = Math.max(0, Math.min(cap, Math.floor(parsed)))
    setSets((prev) => prev.map((s, i) => (i === idx ? { ...s, [key]: clamped } : s)))
  }

  function handleSubmit() {
    if (!online) {
      toast.error("You're offline — reconnect to submit this score.")
      return
    }
    if (!canSubmit || !winnerId) {
      toast.error(statusHint ?? 'Enter valid set scores first.')
      return
    }

    const payloadScores = sets.map((s) => ({
      p1: s.p1 === '' ? 0 : s.p1,
      p2: s.p2 === '' ? 0 : s.p2,
    }))

    // Fire-and-forget: dismiss the card the instant the operator confirms, instead of making
    // them wait on the network round-trip. The mutation (and these onSuccess/onError callbacks)
    // keep running after this component unmounts -- they're owned by the query client, not by
    // this dialog -- so the result toast still lands correctly either way.
    onSubmitStart?.()
    onOpenChange(false)

    const callbacks = {
      onSuccess: () => {
        toast.success(correcting ? 'Score corrected.' : `${winnerName ?? 'Winner'} wins (${p1Sets}–${p2Sets}).`)
        onSubmitted?.()
      },
      // Longer duration than the default -- by the time this can fail, the operator has
      // already moved on to the next court, so a normal 4s toast is easy to miss entirely.
      onError: (err: unknown) => {
        toast.error(extractErrorMessage(err), { duration: 8000 })
        onSubmitError?.()
      },
    }
    if (teamGame) {
      submitTeam.mutate({ gameId: teamGame.id, winnerTeamId: winnerId, scores: payloadScores }, callbacks)
    } else if (match && correcting) {
      correct.mutate({ matchId: match.id, winnerId, scores: payloadScores }, callbacks)
    } else if (match) {
      submit.mutate({ matchId: match.id, winnerId, scores: payloadScores }, callbacks)
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent sheet>
        <DialogHeader>
          <DialogTitle>{correcting ? 'Correct match score' : 'Enter match result'}</DialogTitle>
          <DialogDescription>
            {correcting
              ? `Winner stays ${winnerName ?? 'the recorded winner'}. Update the set scores below.`
              : `Best of ${bestOf} · First to ${rules.points_to_win} (cap ${cap})`}
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          {/* Side-by-side matchup header with live sets-won tally so scores always align with the right player */}
          <div className="flex items-center justify-between gap-2 rounded-xl border border-white/10 bg-ink-deep px-3 py-2.5">
            <div className="flex min-w-0 flex-1 items-center gap-2">
              <InitialsAvatar name={p1Label} seed={p1Id || p1Label} size="sm" variant="mono" />
              <span className="min-w-0 truncate text-sm font-semibold text-court-cream">{p1Label}</span>
            </div>

            <div className="flex shrink-0 items-center gap-1.5 px-1 font-display text-lg tabular-nums">
              <span className={cn(p1Sets > p2Sets ? 'text-ember-500' : 'text-court-cream/70')}>{p1Sets}</span>
              <span className="text-xs text-court-cream/60">–</span>
              <span className={cn(p2Sets > p1Sets ? 'text-ember-500' : 'text-court-cream/70')}>{p2Sets}</span>
            </div>

            <div className="flex min-w-0 flex-1 items-center justify-end gap-2">
              <span className="min-w-0 truncate text-right text-sm font-semibold text-court-cream">{p2Label}</span>
              <InitialsAvatar name={p2Label} seed={p2Id || p2Label} size="sm" variant="mono" />
            </div>
          </div>

          {/* Per-set score inputs */}
          <div className="space-y-2">
            {sets.map((set, idx) => {
              const p1WonSet = set.p1 !== '' && set.p2 !== '' && set.p1 > set.p2
              const p2WonSet = set.p1 !== '' && set.p2 !== '' && set.p2 > set.p1
              return (
                <div key={idx} className="flex items-center gap-2">
                  <span className="w-7 shrink-0 text-xs font-bold uppercase tracking-wide text-court-cream/60">
                    S{idx + 1}
                  </span>

                  <div className="flex min-w-0 flex-1 items-center gap-2">
                    <input
                      type="number"
                      inputMode="numeric"
                      min={0}
                      max={cap}
                      placeholder="0"
                      value={set.p1}
                      onFocus={(e) => e.target.select()}
                      onChange={(e) => updateSet(idx, 'p1', e.target.value)}
                      aria-label={`Set ${idx + 1} score for ${p1Label}`}
                      className={cn(
                        'h-12 w-full min-w-0 rounded-xl border bg-ink-deep text-center font-display text-xl tabular-nums transition-colors focus-visible:border-ember-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ember-500/40',
                        p1WonSet ? 'border-ember-500 text-court-cream' : 'border-white/15 text-court-cream/70'
                      )}
                    />
                    <span className="shrink-0 text-sm font-bold text-court-cream/60">–</span>
                    <input
                      type="number"
                      inputMode="numeric"
                      min={0}
                      max={cap}
                      placeholder="0"
                      value={set.p2}
                      onFocus={(e) => e.target.select()}
                      onChange={(e) => updateSet(idx, 'p2', e.target.value)}
                      aria-label={`Set ${idx + 1} score for ${p2Label}`}
                      className={cn(
                        'h-12 w-full min-w-0 rounded-xl border bg-ink-deep text-center font-display text-xl tabular-nums transition-colors focus-visible:border-ember-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ember-500/40',
                        p2WonSet ? 'border-ember-500 text-court-cream' : 'border-white/15 text-court-cream/70'
                      )}
                    />
                  </div>

                  {bestOf > 1 && (
                    sets.length > 1 ? (
                      <button
                        type="button"
                        onClick={() => setSets((prev) => prev.filter((_, i) => i !== idx))}
                        className="flex size-11 shrink-0 items-center justify-center rounded-full text-court-cream/60 transition-colors hover:bg-danger-bg hover:text-danger active:bg-danger-bg active:text-danger focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ember-500"
                        aria-label={`Remove set ${idx + 1}`}
                      >
                        <X className="size-4" aria-hidden="true" />
                      </button>
                    ) : (
                      <div className="size-11 shrink-0" aria-hidden="true" />
                    )
                  )}
                </div>
              )
            })}

            {sets.length < bestOf && (
              <Button
                type="button"
                variant="outline"
                size="md"
                className="w-full"
                onClick={() => setSets((prev) => [...prev, { p1: '', p2: '' }])}
              >
                <Plus className="size-4" />
                Add set {sets.length + 1} (of {bestOf})
              </Button>
            )}
          </div>

          {/* Derived winner or inline validation hint */}
          {canSubmit && winnerName ? (
            <div className="flex items-center justify-center gap-2 rounded-xl border border-ember-500/35 bg-ember-500/10 px-3 py-2.5 text-sm font-semibold text-court-cream">
              <Trophy className="size-4 shrink-0 text-ember-500" aria-hidden="true" />
              <span className="truncate">
                Winner: {winnerName} ({p1Sets}–{p2Sets})
              </span>
            </div>
          ) : (
            statusHint && (
              <p className="text-center text-xs font-medium text-court-cream/60">{statusHint}</p>
            )
          )}
        </div>

        {!online && (
          <p className="mt-4 flex items-center gap-1.5 text-xs font-semibold text-warning">
            <WifiOff className="size-3.5 shrink-0" aria-hidden="true" />
            You&apos;re offline — reconnect to submit this score.
          </p>
        )}

        <div className="mt-5 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button variant="ghost" size="lg" className="sm:text-sm" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            size="lg"
            className="sm:text-sm"
            loading={submit.isPending || submitTeam.isPending || correct.isPending}
            disabled={!canSubmit || !online}
            onClick={handleSubmit}
          >
            <Check className="size-4" />
            {correcting ? 'Save correction' : 'Confirm result'}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  )
}
