import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import { CalendarClock, RefreshCw, Wand2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { Input, Label } from '@/components/ui/input'
import { BrandLoader } from '@/components/brand/brand-loader'
import { useGenerateSchedule, useScheduleRun } from '@/hooks/use-tournaments'
import { extractErrorMessage } from '@/lib/api/client'
import { formatCurrency, formatPlainDate } from '@/lib/utils'
import type { TournamentFormat } from '@/types/api'

export function ScheduleDialog({
  tournamentId,
  format,
  tournamentDate,
  playerCount,
  participantLabel = 'players',
  isRegenerate = false,
}: {
  tournamentId: string
  format: TournamentFormat
  tournamentDate: string | null
  playerCount: number
  participantLabel?: string
  isRegenerate?: boolean
}) {
  const [open, setOpen] = useState(false)
  const [startTime, setStartTime] = useState('09:00')
  const [fallbackDate, setFallbackDate] = useState('')
  const date = tournamentDate ?? fallbackDate
  const [numGroups, setNumGroups] = useState(2)
  const recommendedRounds = Math.max(1, Math.ceil(Math.log2(playerCount + (playerCount % 2))))
  const maxRounds = Math.max(1, playerCount - 1)
  const [swissRounds, setSwissRounds] = useState<number | ''>('')
  const roundsValue = swissRounds === '' ? recommendedRounds : swissRounds
  const roundsInvalid = format === 'SWISS_KNOCKOUT' && (roundsValue < 1 || roundsValue > maxRounds)
  const [matchesPerPlayer, setMatchesPerPlayer] = useState<number | ''>(3)
  const usesMatchesPerPlayer = format === 'TEAM_FRIENDLY' || format === 'ROUND_ROBIN'
  const matchesPerPlayerInvalid = usesMatchesPerPlayer && (matchesPerPlayer === '' || matchesPerPlayer < 1)
  const generate = useGenerateSchedule(tournamentId)

  // Schedule generation runs in the background (docs/deployment_aws.md WI-2) -- the mutation
  // just queues it and returns a run id; this polls that run until it reaches a terminal
  // status, which is what actually drives the dialog's pending state below.
  const [runId, setRunId] = useState<string | undefined>(undefined)
  const run = useScheduleRun(tournamentId, runId)
  const isPending = generate.isPending || (run.data ? run.data.status === 'QUEUED' || run.data.status === 'RUNNING' || run.data.status === 'DONE' : !!runId)

  useEffect(() => {
    if (!run.data) return
    if (run.data.status === 'APPLIED' && run.data.summary) {
      const res = run.data.summary
      const savingsNote = res.savings > 0 ? ` Saved ${formatCurrency(res.savings)} vs. flat booking.` : ''
      const verb = isRegenerate ? 'Schedule regenerated' : 'Schedule generated'
      toast.success(`${verb} — ${res.scheduled_matches_count} matches, ~${res.total_billable_hours}h, ${formatCurrency(res.total_estimated_cost)}.${savingsNote}`)
      setOpen(false)
      setRunId(undefined)
    } else if (run.data.status === 'FAILED') {
      toast.error(run.data.error ?? 'Scheduling failed.')
      setRunId(undefined)
    } else if (run.data.status === 'SUPERSEDED') {
      setRunId(undefined)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run.data])

  function handleSubmit() {
    generate.mutate(
      {
        // Sent as the literal venue wall-clock time (no UTC conversion) — the CP-SAT
        // solver and every downstream match time are relative to this exact string,
        // so it must match what the court schedule actually displays.
        start_time: `${date}T${startTime}:00`,
        num_groups: format === 'GROUP_KNOCKOUT' ? numGroups : undefined,
        num_swiss_rounds: format === 'SWISS_KNOCKOUT' ? roundsValue : undefined,
        matches_per_player: usesMatchesPerPlayer && matchesPerPlayer !== '' ? matchesPerPlayer : undefined,
      },
      {
        onSuccess: (res) => setRunId(res.run_id),
        onError: (err) => toast.error(extractErrorMessage(err)),
      }
    )
  }

  // The solver can take a real few seconds on a large bracket -- once it's running, closing the
  // dialog (Escape, overlay click, or the corner X, all of which Radix funnels through
  // onOpenChange) would just orphan the mutation with no visible result, so refuse to close
  // until it settles.
  function handleOpenChange(next: boolean) {
    if (!next && isPending) return
    setOpen(next)
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogTrigger asChild>
        {isRegenerate ? (
          <Button size="lg" variant="outline">
            <RefreshCw className="size-4" />
            Regenerate schedule
          </Button>
        ) : (
          <Button size="lg">
            <Wand2 className="size-4" />
            Generate schedule
          </Button>
        )}
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{isRegenerate ? 'Regenerate court schedule' : 'Generate court schedule'}</DialogTitle>
          {!isPending && (
            <DialogDescription>
              {isRegenerate
                ? 'Rebuilds every fixture from the current roster — any withdrawn players are dropped and newly added ones are included. The existing schedule is replaced; this only works before the tournament has started.'
                : 'The solver builds every fixture and assigns courts/times to minimize total duration, then cost.'}
            </DialogDescription>
          )}
        </DialogHeader>

        {isPending ? (
          <div className="flex flex-col items-center gap-2 py-8">
            <BrandLoader label="Generating schedule…" />
            <p className="mt-1 text-center text-xs text-court-cream/60">
              This can take a few seconds for a larger bracket — don&apos;t close this dialog.
            </p>
          </div>
        ) : (
          <>
            <div className="space-y-3.5">
              <div className="space-y-1.5">
                <Label className="flex items-center gap-1.5">
                  <CalendarClock className="size-3.5" />
                  Tournament start time
                </Label>
                <Input type="time" value={startTime} onChange={(e) => setStartTime(e.target.value)} />
                {tournamentDate ? (
                  <p className="text-xs text-court-cream/60">On {formatPlainDate(tournamentDate)}, the date you set for this tournament.</p>
                ) : (
                  <div className="space-y-1.5 pt-1">
                    <Label>Tournament date</Label>
                    <Input type="date" value={fallbackDate} onChange={(e) => setFallbackDate(e.target.value)} />
                  </div>
                )}
              </div>
              {format === 'SWISS_KNOCKOUT' && (
                <div className="space-y-1.5">
                  <Label>Number of Swiss rounds</Label>
                  <Input
                    type="number"
                    min={1}
                    max={maxRounds}
                    value={roundsValue}
                    onChange={(e) => setSwissRounds(e.target.value === '' ? '' : Number(e.target.value))}
                  />
                  <p className="text-xs text-court-cream/60">
                    Recommended {recommendedRounds} for {playerCount} {participantLabel} (max {maxRounds}). Each round pairs similar records without repeating an opponent, then qualifiers enter the knockout.
                  </p>
                </div>
              )}
              {format === 'GROUP_KNOCKOUT' && (
                <div className="space-y-1.5">
                  <Label>Number of groups</Label>
                  <Input type="number" min={1} value={numGroups} onChange={(e) => setNumGroups(Number(e.target.value))} />
                </div>
              )}
              {usesMatchesPerPlayer && (
                <div className="space-y-1.5">
                  <Label>Matches per player</Label>
                  <Input
                    type="number"
                    min={1}
                    value={matchesPerPlayer}
                    onChange={(e) => setMatchesPerPlayer(e.target.value === '' ? '' : Number(e.target.value))}
                  />
                  <p className="text-xs text-court-cream/60">
                    {format === 'TEAM_FRIENDLY'
                      ? "Players on the smaller team get this many distinct cross-team opponents each — the larger team's players split the same total as evenly as possible."
                      : 'Every player gets this many distinct opponents, drawn at random from the whole roster.'}
                  </p>
                </div>
              )}
            </div>
            <DialogFooter>
              <Button variant="ghost" onClick={() => setOpen(false)}>
                Cancel
              </Button>
              <Button
                loading={isPending}
                disabled={!startTime || !date || roundsInvalid || matchesPerPlayerInvalid}
                onClick={handleSubmit}
              >
                {isRegenerate ? 'Regenerate' : 'Generate'}
              </Button>
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}
