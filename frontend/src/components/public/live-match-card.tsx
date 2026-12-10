import { Badge } from '@/components/ui/badge'
import { Card } from '@/components/ui/card'
import { cn } from '@/lib/utils'
import type { LiveViewerMatch } from '@/lib/api/live-public'

// Phase 2.3.1: a fresh, small, read-only card for the public "Live now" section --
// deliberately duplicated from, not abstracted with, the operator tapper's private
// ScoreTile/CompletedGamesRow/LiveStatusBadge (pages/operator/live-scoring-page.tsx). Those
// live under pages/operator/ and aren't shared, and three small presentational pieces reused
// in exactly two places isn't worth a forced shared abstraction yet.

function CompletedGamesRow({ games }: { games: LiveViewerMatch['games'] }) {
  if (games.length === 0) return null
  return (
    <div className="flex flex-wrap justify-center gap-1.5">
      {games.map((game) => (
        <div
          key={game.g}
          className="flex items-center gap-1 rounded-full border border-white/10 bg-white/5 px-2 py-1 text-[11px] font-semibold tabular-nums text-court-cream/70"
        >
          <span className={cn(game.winner === 1 && 'text-court-cream')}>{game.s1}</span>
          <span className="text-court-cream/60">-</span>
          <span className={cn(game.winner === 2 && 'text-court-cream')}>{game.s2}</span>
        </div>
      ))}
    </div>
  )
}

/** One currently in-progress individual match, for the public "Live now" section. Side names
    sit on their own row (not squeezed beside the score, a layout that truncates badly at
    390px -- see Phase 2.2.2's own note on the same bug) so a long name always has room to
    ellipsize instead of overflowing or being cut to a single letter. */
export function LiveMatchCard({ match }: { match: LiveViewerMatch }) {
  return (
    <Card className="space-y-3 p-4">
      <div className="flex items-center justify-between gap-2">
        <Badge variant="live" pulse>
          Live
        </Badge>
        <span className="min-w-0 truncate text-xs font-semibold text-court-cream/60">
          {match.court ? `${match.court} · ` : ''}Game {match.game_no}
        </span>
      </div>

      <div className="flex items-center justify-between gap-2">
        <span className="min-w-0 flex-1 truncate text-sm font-semibold text-court-cream">{match.side1}</span>
        <span className="shrink-0 px-1 text-[11px] font-bold uppercase tracking-wide text-court-cream/60">vs</span>
        <span className="min-w-0 flex-1 truncate text-right text-sm font-semibold text-court-cream">{match.side2}</span>
      </div>

      <div className="flex items-center justify-center gap-3">
        <span className="font-display text-3xl tabular-nums text-court-cream">{match.s1}</span>
        <span className="text-sm font-bold text-court-cream/60">–</span>
        <span className="font-display text-3xl tabular-nums text-court-cream">{match.s2}</span>
      </div>

      <CompletedGamesRow games={match.games} />
    </Card>
  )
}
