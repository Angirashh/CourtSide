import { Check, Clock, MapPin, UserX } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { MatchStatusBadge } from '@/components/ui/status-badge'
import { VsBadge } from '@/components/ui/vs-badge'
import { cn, formatDuration, formatTime, parseUtcTimestamp, playerLabel, winnerSideFromMatch } from '@/lib/utils'
import type { Match, Player } from '@/types/api'

export function FixtureMatchRow({
  match,
  playersById,
  courtName,
  index,
  isNextUp,
  variant = 'default',
}: {
  match: Match
  playersById: Map<string, Player>
  courtName?: string
  index?: number
  isNextUp?: boolean
  /** 'inline' mirrors the "up next" bar's look (ember card, dot + status eyebrow, pill-style
      time/court) -- used by the My Matches tab, where every match (not just the next one)
      deserves that same at-a-glance treatment. */
  variant?: 'default' | 'inline'
}) {
  const p1 = match.player1_id ? playersById.get(match.player1_id) : undefined
  const p2 = match.player2_id ? playersById.get(match.player2_id) : undefined
  const hasScores = !!match.scores?.length
  const isLive = match.status === 'IN_PROGRESS'
  const isCompleted = match.status === 'COMPLETED'
  const winnerSide = winnerSideFromMatch(match)
  const hasWinner = winnerSide !== null
  // Real on-court time, not the scheduled slot -- how long the match actually took.
  const durationMinutes =
    match.is_completed && match.actual_start_time && match.actual_end_time
      ? Math.max(
          0,
          Math.round(
            (parseUtcTimestamp(match.actual_end_time).getTime() - parseUtcTimestamp(match.actual_start_time).getTime()) / 60000
          )
        )
      : null

  const scoresBlock = (
    <MatchScoreboardRows
      match={match}
      p1={p1}
      p2={p2}
      playersById={playersById}
      winnerSide={winnerSide}
      hasWinner={hasWinner}
      hasScores={hasScores}
      isLive={isLive}
    />
  )

  if (variant === 'inline') {
    return (
      <div className="rounded-xl border border-ember-500/25 bg-ink-card px-3 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          {isCompleted ? (
            <MatchStatusBadge status="COMPLETED" className="shrink-0 px-2 py-0.5 text-[11px]" />
          ) : (
            <>
              <span className="relative flex size-1.5 shrink-0">
                {isLive && (
                  <span className="absolute inline-flex size-full animate-ping rounded-full bg-signal opacity-75 motion-reduce:animate-none" />
                )}
                <span
                  className={cn(
                    'relative inline-flex size-1.5 rounded-full',
                    isLive ? 'bg-signal' : 'bg-warning shadow-[0_0_6px_2px_rgba(217,165,63,0.7)]'
                  )}
                />
              </span>

              <span
                className={cn(
                  'shrink-0 font-sans text-[11px] font-bold uppercase tracking-wide',
                  isLive ? 'text-signal' : 'text-warning'
                )}
              >
                {isLive ? 'On court now' : isNextUp ? 'Up next' : 'Scheduled'}
              </span>
            </>
          )}

          {!isLive && !isCompleted && match.scheduled_start_time && (
            <Badge variant="warning" className="shrink-0 gap-1 px-2 py-0.5 text-[11px]">
              <Clock className="size-3" aria-hidden="true" />~{formatTime(match.scheduled_start_time)}
            </Badge>
          )}

          {isCompleted && match.is_walkover && (
            <span className="shrink-0 font-sans text-[11px] font-bold uppercase tracking-wide text-court-cream/60">Walkover</span>
          )}

          {isCompleted && match.is_no_result && (
            <span className="shrink-0 font-sans text-[11px] font-bold uppercase tracking-wide text-court-cream/60">No result</span>
          )}

          {isCompleted && durationMinutes !== null && (
            <span className="inline-flex shrink-0 items-center gap-1 font-sans text-[11px] font-medium text-court-cream/60">
              <Clock className="size-3" aria-hidden="true" />
              {formatDuration(durationMinutes)}
            </span>
          )}

          {courtName && (
            <Badge variant="outline" className="ml-auto shrink-0 gap-1 border-white/15 px-2 py-0.5 text-[11px] text-court-cream/80">
              <MapPin className="size-3 text-ember-400" aria-hidden="true" />
              {courtName}
            </Badge>
          )}
        </div>

        {scoresBlock}
      </div>
    )
  }

  return (
    <div
      className={cn(
        'rounded-xl border px-3 py-2.5 transition-colors',
        isLive
          ? 'border-signal/40 bg-signal/[0.06]'
          : isNextUp
            ? 'border-ember-500/35 bg-ink-card'
            : 'border-white/10 bg-ink-card'
      )}
    >
      <div className="flex items-center justify-between gap-2 text-[11px]">
        <div className="flex min-w-0 items-center gap-2">
          {index !== undefined && (
            <span className="shrink-0 font-mono font-bold uppercase tracking-wide text-court-cream/60 tabular-nums">
              Match {String(index).padStart(2, '0')}
            </span>
          )}

          {isLive ? (
            <span className="inline-flex shrink-0 items-center gap-1.5 font-bold uppercase tracking-wide text-signal">
              <span className="relative flex size-1.5">
                <span className="absolute inline-flex size-full animate-ping rounded-full bg-signal opacity-75 motion-reduce:animate-none" />
                <span className="relative inline-flex size-1.5 rounded-full bg-signal" />
              </span>
              On court
            </span>
          ) : match.status === 'SCHEDULED' && isNextUp ? (
            <span className="inline-flex shrink-0 items-center gap-1.5 font-bold uppercase tracking-wide text-warning">
              <span className="size-1.5 shrink-0 rounded-full bg-warning" />
              Next up
            </span>
          ) : !match.is_completed ? (
            <span className="inline-flex shrink-0 items-center gap-1 font-medium text-court-cream/60">
              {match.scheduled_start_time ? (
                <>
                  <Clock className="size-3" aria-hidden="true" />
                  {formatTime(match.scheduled_start_time)}
                </>
              ) : (
                'Scheduled'
              )}
            </span>
          ) : match.is_walkover ? (
            <span className="shrink-0 font-bold uppercase tracking-wide text-court-cream/60">Walkover</span>
          ) : match.is_no_result ? (
            <span className="shrink-0 font-bold uppercase tracking-wide text-court-cream/60">No result</span>
          ) : match.is_bye ? (
            <span className="shrink-0 font-bold uppercase tracking-wide text-court-cream/60">Bye</span>
          ) : durationMinutes !== null ? (
            <span className="inline-flex shrink-0 items-center gap-1 font-medium text-court-cream/60">
              <Clock className="size-3" aria-hidden="true" />
              {formatDuration(durationMinutes)}
            </span>
          ) : null}
        </div>

        {courtName && (
          <span className="inline-flex min-w-0 shrink-0 items-center gap-1 font-medium text-court-cream/60">
            <MapPin className="size-3 shrink-0 text-ember-400" aria-hidden="true" />
            <span className="truncate">{courtName}</span>
          </span>
        )}
      </div>

      {scoresBlock}
    </div>
  )
}

export function MatchScoreboardRows({
  match,
  p1,
  p2,
  playersById,
  winnerSide,
  hasWinner,
  hasScores,
  isLive,
  compact = false,
}: {
  match: Match
  p1?: Player
  p2?: Player
  playersById: Map<string, Player>
  winnerSide: 1 | 2 | null
  hasWinner: boolean
  hasScores: boolean
  isLive: boolean
  compact?: boolean
}) {
  const p1Scores = hasScores ? match.scores!.map((g) => g.p1) : undefined
  const p2Scores = hasScores ? match.scores!.map((g) => g.p2) : undefined

  const rows = (
    <div className="min-w-0 flex-1 space-y-1">
      <PlayerScoreRow
        label={playerLabel(match.player1_id, playersById)}
        isWinner={winnerSide === 1}
        isLoser={hasWinner && winnerSide !== 1}
        isWithdrawn={!!p1?.is_withdrawn}
        isPlaceholder={!!p1?.is_placeholder}
        team={p1?.team}
        scores={p1Scores}
        opponentScores={p2Scores}
        hasWinner={hasWinner}
        compact={compact}
      />
      <PlayerScoreRow
        label={match.is_bye ? 'Bye' : playerLabel(match.player2_id, playersById)}
        isWinner={winnerSide === 2}
        isLoser={hasWinner && winnerSide !== 2}
        isWithdrawn={!!p2?.is_withdrawn}
        isPlaceholder={!!p2?.is_placeholder || match.is_bye}
        team={match.is_bye ? undefined : p2?.team}
        scores={p2Scores}
        opponentScores={p1Scores}
        hasWinner={hasWinner}
        compact={compact}
      />
    </div>
  )

  if (hasScores || match.is_bye) {
    return <div className={compact ? 'mt-1.5' : 'mt-2'}>{rows}</div>
  }

  return (
    <div className={cn('flex items-center gap-2', compact ? 'mt-1.5' : 'mt-2')}>
      {rows}
      <VsBadge className="mx-0" size="sm" live={isLive} />
    </div>
  )
}

function PlayerScoreRow({
  label,
  isWinner,
  isLoser,
  isWithdrawn,
  isPlaceholder,
  team,
  scores,
  opponentScores,
  hasWinner,
  compact = false,
}: {
  label: string
  isWinner: boolean
  isLoser: boolean
  isWithdrawn: boolean
  isPlaceholder: boolean
  team?: 'A' | 'B' | null
  scores?: number[]
  opponentScores?: number[]
  hasWinner: boolean
  compact?: boolean
}) {
  return (
    <div className="flex items-center justify-between gap-1.5 sm:gap-2">
      <div className="flex min-w-0 items-center gap-1.5">
        {hasWinner && (
          <span
            className={cn(
              'flex shrink-0 items-center justify-center',
              compact ? 'size-3 sm:size-3.5' : 'size-3.5',
              isWinner ? 'text-ember-500' : 'text-transparent'
            )}
            aria-hidden="true"
          >
            {isWinner && <Check className={compact ? 'size-3 sm:size-3.5' : 'size-3.5'} strokeWidth={3} />}
          </span>
        )}
        <span
          className={cn(
            'min-w-0 truncate font-display leading-tight',
            compact ? 'text-[13px] sm:text-[15px]' : 'text-[15px]',
            isPlaceholder
              ? 'italic text-court-cream/60'
              : isWinner
                ? 'font-bold text-court-cream'
                : isLoser
                  ? 'font-medium text-court-cream/60'
                  : 'font-semibold text-court-cream'
          )}
        >
          {label}
        </span>
        {team && (
          <span className="shrink-0 rounded bg-white/10 px-1.5 py-0.5 text-[11px] font-bold uppercase tracking-wide text-court-cream/60">
            Team {team}
          </span>
        )}
        {isWithdrawn && (
          <>
            <UserX className="size-3 shrink-0 text-danger" aria-hidden="true" />
            <span className="sr-only"> (withdrawn)</span>
          </>
        )}
      </div>

      {scores && scores.length > 0 && (
        <div className="flex shrink-0 items-center gap-1 tabular-nums">
          {scores.map((pts, i) => {
            const wonSet = opponentScores ? pts > (opponentScores[i] ?? -1) : false
            return (
              <span
                key={i}
                className={cn(
                  'inline-flex h-5 items-center justify-center rounded font-display text-xs leading-none',
                  compact ? 'min-w-5 px-1 sm:min-w-6 sm:px-1.5' : 'min-w-6 px-1.5',
                  wonSet
                    ? isWinner
                      ? 'bg-ember-500/20 font-bold text-ember-400'
                      : 'bg-white/12 font-bold text-court-cream'
                    : 'bg-white/[0.04] text-court-cream/60'
                )}
              >
                {pts}
              </span>
            )
          })}
        </div>
      )}
    </div>
  )
}
