import { Badge } from '@/components/ui/badge'
import { Card } from '@/components/ui/card'
import { cn } from '@/lib/utils'
import type { LiveViewerMatch } from '@/lib/api/live-public'

// Phase 2.3.1 built this card's first pass; this redesign keeps the same deliberate
// non-abstraction from the operator tapper's private ScoreTile/CompletedGamesRow/
// LiveStatusBadge (pages/operator/live-scoring-page.tsx) -- still two places, still not worth
// a forced shared component.

// `_side_label` (app/live/recovery.py) is the only place a doubles pair's names get joined,
// and it always uses " / " -- there's no `is_doubles` flag on the wire, so splitting on its
// exact separator is the only signal the viewer API gives us for "this side is a pair."
const SIDE_SEPARATOR = ' / '

function sideNames(side: string): string[] {
  return side.split(SIDE_SEPARATOR)
}

const SCORE_CELL_PAST = 'flex h-8 w-8 shrink-0 items-center justify-center'
const SCORE_CELL_LIVE = 'flex h-8 w-11 shrink-0 items-center justify-center'

function SetDots({ wonBy, toWin }: { wonBy: number; toWin: number }) {
  return (
    <div className="flex shrink-0 items-center gap-1" aria-hidden="true">
      {Array.from({ length: toWin }).map((_, i) => (
        <span key={i} className={cn('size-1.5 rounded-full', i < wonBy ? 'bg-ember-500' : 'bg-white/15')} />
      ))}
    </div>
  )
}

/** The live/current set's score -- gets a wider rounded box on `ink-deep` so it reads as an
    active point card inside `ink-card`, with an `ember-500` border on the leading side. */
function LiveSetScore({ value, leading }: { value: number; leading: boolean }) {
  return (
    <div
      className={cn(
        SCORE_CELL_LIVE,
        'rounded-lg border bg-ink-deep text-sm font-display tabular-nums',
        leading ? 'border-ember-500 text-court-cream' : 'border-white/15 text-court-cream/70'
      )}
    >
      {value}
    </div>
  )
}

function PastSetScore({ value, won }: { value: number; won: boolean }) {
  return (
    <div className={cn(SCORE_CELL_PAST, 'text-sm font-semibold tabular-nums', won ? 'text-court-cream' : 'text-court-cream/60')}>
      {value}
    </div>
  )
}

function FutureSetScore() {
  return <div className={cn(SCORE_CELL_PAST, 'text-sm text-court-cream/60')} aria-hidden="true">–</div>
}

function SetHeaderRow({ bestOf, activeSet }: { bestOf: number; activeSet: number }) {
  return (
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
                active ? SCORE_CELL_LIVE : SCORE_CELL_PAST,
                'h-4 text-[11px] font-semibold uppercase leading-none tracking-wide',
                active ? 'text-ember-500' : 'text-court-cream/60'
              )}
            >
              S{setNo}
            </div>
          )
        })}
      </div>
    </div>
  )
}

function SideRow({
  name,
  side,
  bestOf,
  games,
  liveScore,
  activeSet,
  leading,
  serving,
}: {
  name: string
  side: 1 | 2
  bestOf: number
  games: LiveViewerMatch['games']
  liveScore: number
  activeSet: number
  leading: boolean
  serving: boolean
}) {
  const names = sideNames(name)
  const multiSet = bestOf > 1
  const toWin = Math.ceil(bestOf / 2)
  const wonBy = games.filter((g) => g.winner === side).length

  return (
    <div className="flex items-center gap-2.5">
      <div className="flex min-w-0 flex-1 items-center gap-2">
        <div className="min-w-0 flex-1">
          {names.map((partner, i) => (
            <p key={i} className="truncate text-sm font-semibold leading-tight text-court-cream">
              {partner}
            </p>
          ))}
        </div>
        {/* No live-scoring state tracks who's serving yet (not even side-level, let alone
            which doubles partner) -- `serving` is always false today. Kept as a real prop
            rather than deleted so wiring that data in later is a one-line change here, not
            another redesign. */}
        {serving && <span className="size-1.5 shrink-0 rounded-full bg-court-cream/70" aria-label="Serving" />}
        {multiSet && <SetDots wonBy={wonBy} toWin={toWin} />}
      </div>
      <div className="flex shrink-0 items-center gap-1">
        {multiSet
          ? Array.from({ length: bestOf }).map((_, i) => {
              const setNo = i + 1
              const completed = games.find((g) => g.g === setNo)
              if (completed) {
                return <PastSetScore key={setNo} value={side === 1 ? completed.s1 : completed.s2} won={completed.winner === side} />
              }
              if (setNo === activeSet) {
                return <LiveSetScore key={setNo} value={liveScore} leading={leading} />
              }
              return <FutureSetScore key={setNo} />
            })
          : <LiveSetScore value={liveScore} leading={leading} />}
      </div>
    </div>
  )
}

export interface LiveMatchCardProps {
  match: LiveViewerMatch
  /** Tournament's `scoring.best_of` -- 1 means a single-game match (no set columns/dots).
      Defaults to the live-scoring engine's own default (3) for callers that don't have it. */
  bestOf?: number
  /** Which whole side is currently serving, once something tracks it. Always omitted today. */
  servingSide?: 1 | 2 | null
  className?: string
}

/** One currently in-progress individual match, for the public "Live now" section. A 2-row
    scoreboard -- one row per side -- so a long name or a doubles pair's two stacked names
    always has room to truncate or wrap onto its own line instead of fighting the score for
    space (see Phase 2.2.2/2.3.1's own notes on that exact failure mode at 390px). */
export function LiveMatchCard({ match, bestOf = 3, servingSide, className }: LiveMatchCardProps) {
  const multiSet = bestOf > 1
  const isDoubles = sideNames(match.side1).length > 1 || sideNames(match.side2).length > 1
  // If recovery rebuilt state from the last completed game's point log (`game_no` still
  // equals a game already recorded in `match.games`), advance to the next set at 0-0 so
  // the header, S-column highlight, and live score boxes stay aligned.
  const activeSet = Math.min(bestOf, Math.max(match.game_no, match.games.length + 1))
  const gameInProgress = match.game_no > match.games.length
  const liveS1 = gameInProgress ? match.s1 : 0
  const liveS2 = gameInProgress ? match.s2 : 0
  const leadingSide: 1 | 2 | null = liveS1 === liveS2 ? null : liveS1 > liveS2 ? 1 : 2

  const secondaryMeta = [
    isDoubles ? 'Doubles' : null,
    multiSet ? `Set ${activeSet}` : null,
    multiSet ? `Best of ${bestOf}` : '1-set match',
  ].filter((bit): bit is string => !!bit)

  return (
    <Card className={cn('w-full max-w-[480px] space-y-2 p-3 sm:p-3.5', className)}>
      <div className="flex items-center justify-between gap-2">
        <Badge variant="live" pulse className="py-0.5">
          Live
        </Badge>
        <div className="flex min-w-0 items-center gap-1.5 text-xs">
          {match.court && <span className="truncate font-semibold text-court-cream">{match.court}</span>}
          {match.court && secondaryMeta.length > 0 && (
            <span className="shrink-0 text-court-cream/60" aria-hidden="true">
              ·
            </span>
          )}
          {secondaryMeta.length > 0 && (
            <span className="shrink-0 whitespace-nowrap font-medium text-court-cream/60">
              {secondaryMeta.join(' · ')}
            </span>
          )}
        </div>
      </div>

      <div className="space-y-1.5 overflow-x-auto border-t border-white/10 pt-2">
        {multiSet && <SetHeaderRow bestOf={bestOf} activeSet={activeSet} />}

        <SideRow
          name={match.side1}
          side={1}
          bestOf={bestOf}
          games={match.games}
          liveScore={liveS1}
          activeSet={activeSet}
          leading={leadingSide === 1}
          serving={servingSide === 1}
        />
        <SideRow
          name={match.side2}
          side={2}
          bestOf={bestOf}
          games={match.games}
          liveScore={liveS2}
          activeSet={activeSet}
          leading={leadingSide === 2}
          serving={servingSide === 2}
        />
      </div>
    </Card>
  )
}
