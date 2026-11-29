import { useState } from 'react'
import { toast } from 'sonner'
import { Check, Minus, Plus, Trophy, WifiOff } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { useOnlineStatus } from '@/hooks/use-online-status'
import { useCorrectScore, useSubmitScore } from '@/hooks/use-matches'
import { useSubmitTeamGameScore } from '@/hooks/use-team-ties'
import { extractErrorMessage } from '@/lib/api/client'
import { cn, playerLabel } from '@/lib/utils'
import type { Match, Player, TeamTieGame } from '@/types/api'

type SetScore = { p1: number; p2: number }

export function ScoreDialog({
  tournamentId,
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
  const lockedWinnerId = correcting ? match?.winner_id ?? null : null
  const [pickedWinnerId, setPickedWinnerId] = useState<string | null>(lockedWinnerId)
  const [sets, setSets] = useState<SetScore[]>(
    correcting && match?.scores?.length ? match.scores : [{ p1: 0, p2: 0 }]
  )
  const submit = useSubmitScore(tournamentId)
  const correct = useCorrectScore(tournamentId)
  const submitTeam = useSubmitTeamGameScore(tournamentId)
  const online = useOnlineStatus()

  const p1Id = match?.player1_id ?? teamIds?.[0] ?? ''
  const p2Id = match?.player2_id ?? teamIds?.[1] ?? ''
  const p1Label = match ? playerLabel(match.player1_id, playersById) : teamNames?.[0] ?? 'Team 1'
  const p2Label = match ? playerLabel(match.player2_id, playersById) : teamNames?.[1] ?? 'Team 2'

  const p1Sets = sets.filter((s) => s.p1 > s.p2).length
  const p2Sets = sets.filter((s) => s.p2 > s.p1).length
  // The scoreboard decides the winner; tapping a name only overrides it (e.g. a retirement).
  // When correcting, the winner is locked to whatever's already recorded -- see lockedWinnerId.
  const scoreWinnerId = p1Sets > p2Sets ? p1Id : p2Sets > p1Sets ? p2Id : null
  const winnerId = lockedWinnerId ?? pickedWinnerId ?? scoreWinnerId

  function updateSet(idx: number, key: keyof SetScore, value: number) {
    setPickedWinnerId(null)
    setSets((prev) => prev.map((s, i) => (i === idx ? { ...s, [key]: Math.max(0, Math.min(99, value || 0)) } : s)))
  }

  function pickWinner(id: string | null) {
    if (correcting) return
    setPickedWinnerId(id)
    // Pre-fill the winner's side of an untouched first set so the score can't start out backwards.
    setSets((prev) =>
      prev.length === 1 && prev[0].p1 === 0 && prev[0].p2 === 0
        ? [id === p1Id ? { p1: 21, p2: 0 } : { p1: 0, p2: 21 }]
        : prev
    )
  }

  function handleSubmit() {
    if (!online) {
      toast.error("You're offline — reconnect to submit this score.")
      return
    }
    if (!winnerId) {
      toast.error('Enter the score or tap the winner first.')
      return
    }
    const winnerSets = winnerId === p1Id ? p1Sets : p2Sets
    const loserSets = winnerId === p1Id ? p2Sets : p1Sets
    if (winnerSets <= loserSets) {
      toast.error('These scores don’t match the selected winner. Check each set is entered under the right player.')
      return
    }
    // Fire-and-forget: dismiss the card the instant the operator confirms, instead of making
    // them wait on the network round-trip. The mutation (and these onSuccess/onError callbacks)
    // keep running after this component unmounts -- they're owned by the query client, not by
    // this dialog -- so the result toast still lands correctly either way.
    onSubmitStart?.()
    onOpenChange(false)

    const callbacks = {
        onSuccess: () => {
          toast.success(correcting ? 'Score corrected.' : `${winnerId === p1Id ? p1Label : p2Label} wins.`)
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
      submitTeam.mutate({ gameId: teamGame.id, winnerTeamId: winnerId, scores: sets }, callbacks)
    } else if (match && correcting) {
      correct.mutate({ matchId: match.id, winnerId, scores: sets }, callbacks)
    } else if (match) {
      submit.mutate({ matchId: match.id, winnerId, scores: sets }, callbacks)
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent sheet>
        <DialogHeader>
          <DialogTitle>{correcting ? 'Correct score' : 'Submit score'}</DialogTitle>
          <DialogDescription>
            {correcting
              ? `Fixing a mis-entered score. The winner stays ${winnerId === p1Id ? p1Label : p2Label} — only the set scores can change.`
              : 'Enter each set, or just tap the winner.'}
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-5">
          <div className="space-y-3">
            {sets.map((set, idx) => (
              <div key={idx} className="rounded-xl border border-white/10 bg-white/5 p-3">
                <div className="mb-2 flex items-center justify-between">
                  <span className="text-[11px] font-bold uppercase tracking-wide text-court-cream/60">Set {idx + 1}</span>
                  {sets.length > 1 && (
                    <button
                      type="button"
                      onClick={() => setSets((prev) => prev.filter((_, i) => i !== idx))}
                      className="flex size-11 items-center justify-center rounded-full text-court-cream/60 transition-colors hover:bg-danger-bg hover:text-danger active:bg-danger-bg active:text-danger focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ember-500"
                      aria-label={`Remove set ${idx + 1}`}
                    >
                      <Minus className="size-4" aria-hidden="true" />
                    </button>
                  )}
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <ScoreStepper label={p1Label} value={set.p1} onChange={(v) => updateSet(idx, 'p1', v)} />
                  <ScoreStepper label={p2Label} value={set.p2} onChange={(v) => updateSet(idx, 'p2', v)} />
                </div>
              </div>
            ))}
            {sets.length < 3 && (
              <Button type="button" variant="outline" className="w-full" onClick={() => setSets((prev) => [...prev, { p1: 0, p2: 0 }])}>
                <Plus className="size-4" />
                Add set
              </Button>
            )}
          </div>

          <div className={cn(correcting && 'pointer-events-none opacity-60')}>
            <p className="mb-2 text-[11px] font-bold uppercase tracking-wide text-court-cream/60">
              Winner{correcting && ' (locked)'}
            </p>
            <div className="grid grid-cols-2 gap-2.5">
              <WinnerOption label={p1Label} active={winnerId === p1Id} onClick={() => pickWinner(p1Id)} />
              <WinnerOption label={p2Label} active={winnerId === p2Id} onClick={() => pickWinner(p2Id)} />
            </div>
          </div>
        </div>

        {!online && (
          <p className="mt-4 flex items-center gap-1.5 text-xs font-semibold text-warning">
            <WifiOff className="size-3.5 shrink-0" aria-hidden="true" />
            You&apos;re offline — reconnect to submit this score.
          </p>
        )}

        <div className="mt-6 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button variant="ghost" size="lg" className="sm:h-10 sm:text-sm" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            size="lg"
            className="sm:h-10 sm:text-sm"
            loading={submit.isPending || submitTeam.isPending || correct.isPending}
            disabled={!winnerId || !online}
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

function ScoreStepper({ label, value, onChange }: { label: string; value: number; onChange: (v: number) => void }) {
  return (
    <div className="min-w-0">
      <p className="mb-1.5 truncate text-center text-xs font-semibold text-court-cream/60">{label}</p>
      <div className="flex items-stretch gap-1.5">
        <button
          type="button"
          onClick={() => onChange(value - 1)}
          className="flex h-12 w-11 shrink-0 items-center justify-center rounded-lg border border-white/20 bg-ink-card text-court-cream/60 transition-colors hover:bg-white/10 active:scale-95 active:bg-white/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ember-500"
          aria-label={`Decrease ${label}`}
        >
          <Minus className="size-4" aria-hidden="true" />
        </button>
        <input
          type="number"
          inputMode="numeric"
          min={0}
          value={value}
          onFocus={(e) => e.target.select()}
          onChange={(e) => onChange(Number(e.target.value))}
          className="h-12 w-full min-w-0 rounded-lg border border-white/20 bg-ink-card text-center font-display text-2xl text-court-cream focus-visible:border-ember-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ember-500/40"
          aria-label={`${label} score`}
        />
        <button
          type="button"
          onClick={() => onChange(value + 1)}
          className="flex h-12 w-11 shrink-0 items-center justify-center rounded-lg border border-white/20 bg-ink-card text-court-cream/60 transition-colors hover:bg-white/10 active:scale-95 active:bg-white/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ember-500"
          aria-label={`Increase ${label}`}
        >
          <Plus className="size-4" aria-hidden="true" />
        </button>
      </div>
    </div>
  )
}

function WinnerOption({ label, active, onClick }: { label: string; active: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        'flex min-h-14 flex-col items-center justify-center gap-1.5 rounded-xl border-2 px-3 py-3 text-center transition-[border-color,background-color,box-shadow,transform] hover:border-ember-400/60 active:scale-[0.98] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ember-500 focus-visible:ring-offset-2 focus-visible:ring-offset-ink',
        active ? 'border-ember-500 bg-ember-500/15 shadow-sm' : 'border-white/20'
      )}
    >
      <Trophy className={cn('size-5', active ? 'text-ember-500' : 'text-court-cream/60')} aria-hidden="true" />
      <span className={cn('max-w-full truncate text-sm font-bold', active ? 'text-court-cream' : 'text-court-cream/60')}>{label}</span>
    </button>
  )
}
