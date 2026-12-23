import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ChevronRight, Crown, Medal, Swords, Trophy, Zap } from 'lucide-react'
import { Card } from '@/components/ui/card'
import { InitialsAvatar } from '@/components/ui/avatar'
import { formatMeta } from '@/lib/tournament-format'
import { cn } from '@/lib/utils'
import type { AthleteFormResult, AthleteInsights, AthleteRival, AthleteTournamentHistoryEntry, MatchStage } from '@/types/api'

/** "self" = the signed-in player's own page (second person, encouraging empty states);
    "public" = someone else looking at this profile (neutral copy, empty sections hidden). */
export type ProfilePerspective = 'self' | 'public'

const STAGE_LABEL: Record<MatchStage, string> = {
  GROUP: 'Group stage',
  SWISS: 'Swiss round',
  ROUND_ROBIN: 'Round robin',
  CROSSOVER: 'Crossover',
  KNOCKOUT: 'Knockout',
}

export function SectionHeading({ title, hint }: { title: string; hint?: string }) {
  return (
    <div className="mb-3 flex items-baseline justify-between gap-3">
      <h2 className="font-display text-lg text-court-cream">{title}</h2>
      {hint && <p className="truncate text-xs text-court-cream/60">{hint}</p>}
    </div>
  )
}

function OpponentName({ name, athleteId, className }: { name: string; athleteId: string | null; className?: string }) {
  if (!athleteId) return <span className={className}>{name}</span>
  return (
    <Link to={`/players/${athleteId}`} className={cn('underline-offset-2 hover:text-ember-400 hover:underline', className)}>
      {name}
    </Link>
  )
}

function GameScores({ games, won }: { games: [number, number][]; won: boolean }) {
  if (games.length === 0) return <span className="text-xs text-court-cream/60">No score recorded</span>
  return (
    <span className="flex flex-wrap gap-1.5">
      {games.map(([mine, theirs], i) => (
        <span
          key={i}
          className={cn(
            'rounded-md px-1.5 py-0.5 text-xs font-semibold tabular-nums',
            mine > theirs ? 'bg-ember-500/15 text-ember-300' : 'bg-white/[0.06] text-court-cream/60'
          )}
        >
          {mine}–{theirs}
        </span>
      ))}
      <span className="sr-only">{won ? 'Won' : 'Lost'}</span>
    </span>
  )
}

// =====================================================================
// RECENT FORM
// =====================================================================
/** Last-10 W/L strip (oldest left, newest right, like a form guide) -- tap any pill to see that
    match's opponent and scoreline underneath. Defaults to the most recent match. */
export function RecentFormCard({ insights }: { insights: AthleteInsights }) {
  const form = insights.recent_form
  const [selectedId, setSelectedId] = useState<string | null>(null)
  if (form.length === 0) return null

  const chronological = [...form].reverse()
  const selected = form.find((f) => f.match_id === selectedId) ?? form[0]
  const wins = form.filter((f) => f.won).length

  return (
    <section>
      <SectionHeading title="Recent form" hint={`${wins}W ${form.length - wins}L in last ${form.length}`} />
      <Card className="animate-fade-up p-4 sm:p-5">
        <div className="flex items-center gap-1.5 sm:gap-2" role="listbox" aria-label="Recent results, oldest to newest">
          {chronological.map((f, i) => {
            const active = f.match_id === selected.match_id
            const isLatest = i === chronological.length - 1
            return (
              <button
                key={f.match_id}
                type="button"
                role="option"
                aria-selected={active}
                aria-label={`${f.won ? 'Won' : 'Lost'} vs ${f.opponent_name}, ${f.tournament_name}`}
                onClick={() => setSelectedId(f.match_id)}
                className={cn(
                  'relative flex aspect-square min-w-0 flex-1 items-center justify-center rounded-lg text-xs font-bold transition-[transform,box-shadow] duration-fast active:scale-95 sm:max-w-11 sm:text-sm',
                  f.won ? 'bg-ember-500 text-ink-deep' : 'bg-white/[0.08] text-court-cream/70',
                  active && 'ring-2 ring-court-cream ring-offset-2 ring-offset-ink-card'
                )}
              >
                {f.won ? 'W' : 'L'}
                {isLatest && (
                  <span className="absolute -top-1 right-0.5 size-1.5 rounded-full bg-court-cream" aria-hidden="true" />
                )}
              </button>
            )
          })}
        </div>

        <div className="mt-4 flex items-start justify-between gap-3 border-t border-white/10 pt-4">
          <div className="min-w-0">
            <p className="text-sm text-court-cream">
              <span className={cn('font-bold', selected.won ? 'text-ember-400' : 'text-court-cream/60')}>
                {selected.won ? 'Won' : 'Lost'}
              </span>{' '}
              vs <OpponentName name={selected.opponent_name} athleteId={selected.opponent_athlete_id} className="font-semibold" />
            </p>
            <p className="mt-0.5 truncate text-xs text-court-cream/60">
              {selected.tournament_name} · {STAGE_LABEL[selected.stage]}
            </p>
          </div>
          <div className="shrink-0">
            <GameScores games={selected.games} won={selected.won} />
          </div>
        </div>
      </Card>
    </section>
  )
}

// =====================================================================
// TROPHY CABINET
// =====================================================================
export function TrophyCabinet({ insights, perspective }: { insights: AthleteInsights; perspective: ProfilePerspective }) {
  const empty = insights.podiums === 0
  if (empty && perspective === 'public') return null

  return (
    <section>
      <SectionHeading title="Trophy cabinet" />
      {empty ? (
        <Card className="flex items-center gap-3 border-dashed p-4 text-sm text-court-cream/60">
          <Trophy className="size-5 shrink-0 text-ember-500/70" aria-hidden="true" />
          Your first podium is waiting. Finish top 3 in a tournament to start your cabinet.
        </Card>
      ) : (
        <div className="grid grid-cols-3 gap-3">
          <CabinetTile icon={Crown} value={insights.titles} label={insights.titles === 1 ? 'Title' : 'Titles'} highlight />
          <CabinetTile icon={Medal} value={insights.runner_ups} label="Runner-up" />
          <CabinetTile icon={Trophy} value={insights.podiums} label="Podiums" />
        </div>
      )}
    </section>
  )
}

function CabinetTile({
  icon: Icon,
  value,
  label,
  highlight,
}: {
  icon: typeof Trophy
  value: number
  label: string
  highlight?: boolean
}) {
  const lit = value > 0
  return (
    <Card
      className={cn(
        'flex flex-col items-center gap-1.5 p-3 text-center sm:p-4',
        highlight && lit && 'border-ember-500/40 bg-gradient-to-b from-ember-500/15 to-ink-card'
      )}
    >
      <Icon className={cn('size-5', lit ? 'text-ember-400' : 'text-court-cream/60')} aria-hidden="true" />
      <p className={cn('font-display text-2xl tabular-nums leading-none', lit ? 'text-court-cream' : 'text-court-cream/60')}>{value}</p>
      <p className="text-[11px] font-semibold text-court-cream/60 sm:text-xs">{label}</p>
    </Card>
  )
}

// =====================================================================
// GAME STATS GRID
// =====================================================================
export function GameStatsGrid({ insights, perspective }: { insights: AthleteInsights; perspective: ProfilePerspective }) {
  const totalGames = insights.games_won + insights.games_lost
  if (totalGames === 0) return null
  const margin = insights.avg_point_margin_per_game
  const ko = insights.knockout_matches_played

  return (
    <section>
      <SectionHeading title={perspective === 'self' ? 'Your game' : 'On court'} hint="Byes & walkovers not counted" />
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <StatTile
          label="Games won"
          value={`${Math.round(insights.game_win_rate_percentage)}%`}
          hint={`${insights.games_won} of ${totalGames} games`}
          ratio={insights.games_won / totalGames}
        />
        <StatTile
          label="Point margin"
          value={`${margin > 0 ? '+' : ''}${margin.toFixed(1)}`}
          hint="avg. per game"
          tone={margin > 0 ? 'good' : margin < 0 ? 'bad' : undefined}
        />
        <StatTile
          label="Deciding games"
          value={insights.deciding_games_played ? `${insights.deciding_games_won}/${insights.deciding_games_played}` : '—'}
          hint="won when it went the distance"
          ratio={insights.deciding_games_played ? insights.deciding_games_won / insights.deciding_games_played : undefined}
        />
        <StatTile
          label="Close games"
          value={insights.close_games_played ? `${insights.close_games_won}/${insights.close_games_played}` : '—'}
          hint="decided by 2 points or less"
          ratio={insights.close_games_played ? insights.close_games_won / insights.close_games_played : undefined}
        />
        <StatTile label="Straight-game wins" value={insights.straight_game_wins} hint="without dropping a game" />
        <StatTile label="Comebacks" value={insights.comeback_wins} hint="won after losing game 1" />
        <StatTile
          label="Knockout record"
          value={ko ? `${insights.knockout_matches_won}–${ko - insights.knockout_matches_won}` : '—'}
          hint="win–loss when it's do or die"
        />
        <StatTile label="Best win streak" value={insights.longest_win_streak} hint="matches in a row" />
      </div>
    </section>
  )
}

function StatTile({
  label,
  value,
  hint,
  ratio,
  tone,
}: {
  label: string
  value: string | number
  hint: string
  ratio?: number
  tone?: 'good' | 'bad'
}) {
  return (
    <Card className="flex flex-col p-3.5 sm:p-4">
      <p className="text-[11px] font-semibold uppercase tracking-wide text-court-cream/60">{label}</p>
      <p
        className={cn(
          'mt-1.5 font-display text-2xl tabular-nums leading-none',
          tone === 'good' ? 'text-ember-400' : tone === 'bad' ? 'text-court-cream/70' : 'text-court-cream'
        )}
      >
        {value}
      </p>
      {ratio !== undefined && (
        <div className="mt-2.5 h-1.5 overflow-hidden rounded-full bg-white/10" aria-hidden="true">
          <div className="h-full rounded-full bg-ember-500" style={{ width: `${Math.round(ratio * 100)}%` }} />
        </div>
      )}
      <p className="mt-auto pt-2 text-[11px] leading-snug text-court-cream/60">{hint}</p>
    </Card>
  )
}

// =====================================================================
// BIGGEST WIN
// =====================================================================
export function BiggestWinCard({ win }: { win: AthleteFormResult | null }) {
  if (!win || win.games.length === 0) return null
  return (
    <Card className="flex items-center gap-3 p-4">
      <div className="flex size-10 shrink-0 items-center justify-center rounded-full bg-ember-500/15">
        <Zap className="size-5 text-ember-400" aria-hidden="true" />
      </div>
      <div className="min-w-0 flex-1">
        <p className="text-[11px] font-semibold uppercase tracking-wide text-court-cream/60">Biggest win</p>
        <p className="mt-0.5 truncate text-sm text-court-cream">
          vs <OpponentName name={win.opponent_name} athleteId={win.opponent_athlete_id} className="font-semibold" />
          <span className="text-court-cream/60"> · {win.tournament_name}</span>
        </p>
      </div>
      <div className="shrink-0">
        <GameScores games={win.games} won />
      </div>
    </Card>
  )
}

// =====================================================================
// RIVALS
// =====================================================================
export function RivalsCard({
  rivals,
  opponentsFaced,
  perspective,
}: {
  rivals: AthleteRival[]
  opponentsFaced: number
  perspective: ProfilePerspective
}) {
  if (rivals.length === 0) {
    if (perspective === 'public') return null
    return (
      <section>
        <SectionHeading title="Rivals" />
        <Card className="flex items-center gap-3 border-dashed p-4 text-sm text-court-cream/60">
          <Swords className="size-5 shrink-0 text-ember-500/70" aria-hidden="true" />
          Play the same opponent twice and your head-to-head record shows up here.
        </Card>
      </section>
    )
  }

  return (
    <section>
      <SectionHeading title="Rivals" hint={`${opponentsFaced} different opponents faced`} />
      <Card className="divide-y divide-white/10 p-0">
        {rivals.map((r) => (
          <RivalRow key={r.opponent_athlete_id ?? r.opponent_name} rival={r} perspective={perspective} />
        ))}
      </Card>
    </section>
  )
}

function RivalRow({ rival, perspective }: { rival: AthleteRival; perspective: ProfilePerspective }) {
  const leadText =
    rival.won > rival.lost
      ? perspective === 'self' ? 'You lead' : 'Leads'
      : rival.won < rival.lost
        ? perspective === 'self' ? 'They lead' : 'Trails'
        : 'All square'
  const content = (
    <>
      <InitialsAvatar name={rival.opponent_name} seed={rival.opponent_athlete_id ?? rival.opponent_name} size="md" />
      <div className="min-w-0 flex-1">
        <div className="flex items-baseline justify-between gap-2">
          <p className="truncate text-sm font-semibold text-court-cream">{rival.opponent_name}</p>
          <p className="shrink-0 font-display text-base tabular-nums text-court-cream">
            <span className={rival.won >= rival.lost ? 'text-ember-400' : undefined}>{rival.won}</span>
            <span className="text-court-cream/60"> – </span>
            {rival.lost}
          </p>
        </div>
        <div className="mt-1.5 flex h-1.5 gap-0.5 overflow-hidden rounded-full" aria-hidden="true">
          <div className="h-full bg-ember-500" style={{ flexGrow: rival.won || 0.0001 }} />
          <div className="h-full bg-white/15" style={{ flexGrow: rival.lost || 0.0001 }} />
        </div>
        <p className="mt-1.5 text-[11px] text-court-cream/60">
          {leadText} · {rival.played} meetings
        </p>
      </div>
      {rival.opponent_athlete_id && <ChevronRight className="size-4 shrink-0 text-court-cream/60" aria-hidden="true" />}
    </>
  )
  const className = 'flex items-center gap-3 p-4'
  return rival.opponent_athlete_id ? (
    <Link
      to={`/players/${rival.opponent_athlete_id}`}
      className={cn(className, 'transition-colors hover:bg-white/[0.03] active:bg-white/[0.05]')}
      aria-label={`${rival.opponent_name}: ${rival.won} wins, ${rival.lost} losses. ${leadText}.`}
    >
      {content}
    </Link>
  ) : (
    <div className={className}>{content}</div>
  )
}

// =====================================================================
// TOURNAMENT HISTORY
// =====================================================================
function placementLabel(p: number | null): { text: string; className: string } | null {
  if (p === 1) return { text: 'Champion', className: 'bg-ember-500 text-ink-deep' }
  if (p === 2) return { text: 'Runner-up', className: 'bg-ember-500/20 text-ember-300' }
  if (p === 3) return { text: '3rd', className: 'bg-white/10 text-court-cream' }
  if (p !== null && p > 3) return { text: `${p}th`, className: 'bg-white/[0.06] text-court-cream/60' }
  return null
}

function formatHistoryDate(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })
}

export function TournamentHistoryList({ history }: { history: AthleteTournamentHistoryEntry[] }) {
  if (history.length === 0) return null
  return (
    <section>
      <SectionHeading title="Tournament history" hint={`${history.length} played`} />
      <Card className="divide-y divide-white/10 p-0">
        {history.map((h) => {
          const placement = placementLabel(h.final_placement)
          const meta = formatMeta[h.format] as (typeof formatMeta)[keyof typeof formatMeta] | undefined
          const Icon = meta?.icon ?? Trophy
          return (
            <Link
              key={h.tournament_id}
              to={`/tournaments/${h.tournament_id}`}
              className="flex items-center gap-3 p-4 transition-colors hover:bg-white/[0.03] active:bg-white/[0.05]"
            >
              <div className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-white/[0.06]">
                {h.final_placement === 1 ? (
                  <Crown className="size-5 text-ember-400" aria-hidden="true" />
                ) : (
                  <Icon className="size-4 text-court-cream/60" aria-hidden="true" />
                )}
              </div>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-semibold text-court-cream">{h.tournament_name}</p>
                <p className="mt-0.5 truncate text-xs text-court-cream/60">
                  {[formatHistoryDate(h.tournament_date), meta?.label].filter(Boolean).join(' · ')}
                </p>
              </div>
              <div className="flex shrink-0 flex-col items-end gap-1">
                {placement && (
                  <span className={cn('rounded-full px-2 py-0.5 text-[11px] font-bold', placement.className)}>{placement.text}</span>
                )}
                <span className="text-xs tabular-nums text-court-cream/60">
                  {h.matches_won}W–{h.matches_played - h.matches_won}L
                </span>
              </div>
            </Link>
          )
        })}
      </Card>
    </section>
  )
}
