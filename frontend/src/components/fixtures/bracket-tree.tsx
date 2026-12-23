import { useLayoutEffect, useMemo, useRef, useState } from 'react'
import { motion } from 'framer-motion'
import { Clock, MapPin, Trophy } from 'lucide-react'
import { cn, formatTime, playerLabel, winnerSideFromMatch } from '@/lib/utils'
import { MatchScoreboardRows } from './fixture-match-row'
import type { Match, Player } from '@/types/api'

function roundLabel(roundIndex: number, totalRounds: number): string {
  const fromEnd = totalRounds - roundIndex
  if (fromEnd === 1) return 'Final'
  if (fromEnd === 2) return 'Semifinal'
  if (fromEnd === 3) return 'Quarterfinal'
  return `Round ${roundIndex + 1}`
}

interface Edge {
  id: string
  x1: number
  y1: number
  x2: number
  y2: number
  advanced: boolean
}

const LINE_IDLE = 'rgba(255, 255, 255, 0.22)'
const LINE_ADVANCED = 'var(--color-ember-500)'

export function BracketTree({
  matches,
  playersById,
  courtsById,
}: {
  matches: Match[]
  playersById: Map<string, Player>
  courtsById: Map<string, string>
}) {
  const byRound = useMemo(() => {
    const rounds = Array.from(new Set(matches.map((m) => m.round_num))).sort((a, b) => a - b)
    return rounds.map((r) => matches.filter((m) => m.round_num === r).sort((a, b) => a.id.localeCompare(b.id)))
  }, [matches])
  const rounds = byRound.map((r) => r[0]?.round_num)
  const champion = matches.find((m) => m.round_num === rounds[rounds.length - 1] && m.is_completed)
  const roundStartNumbers = useMemo(
    () => byRound.map((_, roundIdx) => byRound.slice(0, roundIdx).reduce((sum, round) => sum + round.length, 0)),
    [byRound]
  )

  const contentRef = useRef<HTMLDivElement>(null)
  const cardRefs = useRef(new Map<string, HTMLDivElement>())
  const [edges, setEdges] = useState<Edge[]>([])
  const [canvasSize, setCanvasSize] = useState({ width: 0, height: 0 })

  useLayoutEffect(() => {
    const content = contentRef.current
    if (!content) return

    function measure() {
      const containerRect = content!.getBoundingClientRect()
      if (containerRect.width === 0) return
      const nextEdges: Edge[] = []

      for (let r = 0; r < byRound.length - 1; r++) {
        const sourceRound = byRound[r]
        for (let i = 0; i < sourceRound.length; i++) {
          const sourceMatch = sourceRound[i]
          const targetMatch = byRound[r + 1]?.[Math.floor(i / 2)]
          if (!targetMatch) continue
          const sourceEl = cardRefs.current.get(sourceMatch.id)
          const targetEl = cardRefs.current.get(targetMatch.id)
          if (!sourceEl || !targetEl) continue

          const sRect = sourceEl.getBoundingClientRect()
          const tRect = targetEl.getBoundingClientRect()

          nextEdges.push({
            id: `${sourceMatch.id}->${targetMatch.id}`,
            x1: sRect.right - containerRect.left,
            y1: sRect.top + sRect.height / 2 - containerRect.top,
            x2: tRect.left - containerRect.left,
            y2: tRect.top + tRect.height / 2 - containerRect.top,
            advanced: winnerSideFromMatch(sourceMatch) !== null,
          })
        }
      }

      setEdges(nextEdges)
      setCanvasSize({ width: content!.scrollWidth, height: content!.scrollHeight })
    }

    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(content)
    cardRefs.current.forEach((el) => ro.observe(el))
    window.addEventListener('resize', measure)
    return () => {
      ro.disconnect()
      window.removeEventListener('resize', measure)
    }
  }, [matches, byRound])

  return (
    <div className="space-y-5">
      <div className="overflow-x-auto pb-2 no-scrollbar">
        <div ref={contentRef} className="relative" style={{ width: 'max-content' }}>
          <svg
            className="pointer-events-none absolute left-0 top-0"
            width={canvasSize.width}
            height={canvasSize.height}
            aria-hidden="true"
          >
            {edges.map((e) => {
              const midX = e.x1 + (e.x2 - e.x1) / 2
              const stroke = e.advanced ? LINE_ADVANCED : LINE_IDLE
              return (
                <g key={e.id}>
                  <path
                    d={`M ${e.x1} ${e.y1} H ${midX} V ${e.y2} H ${e.x2}`}
                    fill="none"
                    stroke={stroke}
                    strokeWidth={e.advanced ? 2.25 : 1.75}
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    className="transition-[stroke] duration-slow"
                  />
                  <circle cx={e.x1} cy={e.y1} r={2.5} fill={stroke} />
                  <circle cx={e.x2} cy={e.y2} r={2.5} fill={stroke} />
                </g>
              )
            })}
          </svg>

          <div className="relative flex items-stretch gap-8 sm:gap-12">
            {byRound.map((roundMatches, roundIdx) => (
              <div key={roundIdx} className="flex w-[228px] shrink-0 flex-col sm:w-[280px]">
                <p className="mb-3 text-center font-mono text-[11px] font-bold uppercase tracking-[.16em] text-ember-500">
                  {roundLabel(roundIdx, rounds.length)}
                </p>
                <div
                  className="flex flex-1 flex-col justify-around"
                  style={{ gap: `${12 * Math.pow(1.65, roundIdx)}px` }}
                >
                  {roundMatches.map((match, i) => (
                    <BracketMatchCard
                      key={match.id}
                      match={match}
                      index={roundStartNumbers[roundIdx] + i + 1}
                      playersById={playersById}
                      courtName={match.court_id ? courtsById.get(match.court_id) : undefined}
                      delay={roundIdx * 0.06 + i * 0.04}
                      cardRef={(el) => {
                        if (el) cardRefs.current.set(match.id, el)
                        else cardRefs.current.delete(match.id)
                      }}
                    />
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {champion?.winner_id && (
        <motion.div
          initial={{ opacity: 0, scale: 0.9 }}
          animate={{ opacity: 1, scale: 1 }}
          className="flex items-center justify-center gap-2.5 rounded-2xl border border-ember-500/35 bg-gradient-to-br from-ember-500/15 to-ink-card px-5 py-4"
        >
          <div className="flex size-9 items-center justify-center rounded-full bg-ember-500 text-ink">
            <Trophy className="size-4" aria-hidden="true" />
          </div>
          <p className="font-display text-lg text-court-cream">
            {playerLabel(champion.winner_id, playersById)}{' '}
            <span className="font-sans text-sm text-court-cream/60">wins the title</span>
          </p>
        </motion.div>
      )}
    </div>
  )
}

function BracketMatchCard({
  match,
  index,
  playersById,
  courtName,
  delay,
  cardRef,
}: {
  match: Match
  index: number
  playersById: Map<string, Player>
  courtName?: string
  delay: number
  cardRef: (el: HTMLDivElement | null) => void
}) {
  const p1 = match.player1_id ? playersById.get(match.player1_id) : undefined
  const p2 = match.player2_id ? playersById.get(match.player2_id) : undefined
  const hasScores = !!match.scores?.length
  const isLive = match.status === 'IN_PROGRESS'
  const winnerSide = winnerSideFromMatch(match)
  const hasWinner = winnerSide !== null

  return (
    <motion.div
      ref={cardRef}
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      transition={{ delay, duration: 0.25 }}
      className={cn(
        'relative w-full overflow-hidden rounded-xl border px-2.5 py-2 shadow-sm sm:px-3 sm:py-2.5',
        isLive ? 'border-signal/40 bg-signal/[0.06]' : 'border-white/10 bg-ink-card'
      )}
    >
      <div className="flex items-center justify-between gap-1.5 text-[11px]">
        <div className="flex min-w-0 items-center gap-1.5">
          <span className="shrink-0 font-mono font-bold uppercase tracking-wide text-court-cream/60 tabular-nums">
            <span className="sm:hidden">M{index}</span>
            <span className="hidden sm:inline">Match {String(index).padStart(2, '0')}</span>
          </span>
          {isLive ? (
            <span className="inline-flex shrink-0 items-center gap-1 font-bold uppercase tracking-wide text-signal">
              <span className="relative flex size-1.5">
                <span className="absolute inline-flex size-full animate-ping rounded-full bg-signal opacity-75 motion-reduce:animate-none" />
                <span className="relative inline-flex size-1.5 rounded-full bg-signal" />
              </span>
              Live
            </span>
          ) : match.is_walkover ? (
            <span className="truncate font-bold uppercase tracking-wide text-court-cream/60">WO</span>
          ) : match.is_no_result ? (
            <span className="truncate font-bold uppercase tracking-wide text-court-cream/60">NR</span>
          ) : !match.is_completed && match.scheduled_start_time ? (
            <span className="inline-flex min-w-0 items-center gap-1 truncate font-medium text-court-cream/60">
              <Clock className="size-3 shrink-0" aria-hidden="true" />
              <span className="truncate">{formatTime(match.scheduled_start_time)}</span>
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

      <MatchScoreboardRows
        match={match}
        p1={p1}
        p2={p2}
        playersById={playersById}
        winnerSide={winnerSide}
        hasWinner={hasWinner}
        hasScores={hasScores}
        isLive={isLive}
        compact
      />
    </motion.div>
  )
}
