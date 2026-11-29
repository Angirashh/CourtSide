import { motion } from 'framer-motion'
import { ArrowDown, ArrowRight, ArrowUp, Minus, UserX } from 'lucide-react'
import { cn } from '@/lib/utils'
import type { StandingRow } from '@/lib/standings'

export function GroupStandingsTable({ title, rows, qualifySlots = 2 }: { title: string; rows: StandingRow[]; qualifySlots?: number }) {
  return (
    <div className="overflow-hidden rounded-2xl border border-white/14 bg-ink-card">
      <div className="flex items-center justify-between bg-ink px-4 py-2.5">
        <h4 className="font-display text-xl leading-none text-court-cream">{title.replace(/_/g, ' ')}</h4>
        {qualifySlots > 0 && (
          <span className="flex items-center gap-1 font-sans text-[11px] font-bold uppercase tracking-wide text-ember-500">
            Top {qualifySlots} advance <ArrowRight className="size-3" aria-hidden="true" />
          </span>
        )}
      </div>
      <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-white/14 text-left font-sans text-[11px] uppercase tracking-wide text-court-cream/60">
            <th className="px-4 py-2 font-semibold">#</th>
            <th className="px-2 py-2 font-semibold">Player</th>
            <th className="px-2 py-2 text-center font-semibold">P</th>
            <th className="px-2 py-2 text-center font-semibold">W-L</th>
            <th className="px-2 py-2 text-center font-semibold">Pts</th>
            <th className="px-2 py-2 text-center font-semibold">
              Diff
              <span className="sr-only"> (rally point difference)</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, idx) => (
            <motion.tr
              key={row.playerId}
              layout
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              transition={{ opacity: { delay: idx * 0.03 }, layout: { type: 'spring', stiffness: 380, damping: 32 } }}
              className={cn(
                'border-t border-white/[0.07] transition-colors',
                qualifySlots > 0 && idx < qualifySlots && !row.isWithdrawn && 'bg-ember-500/[0.07]',
                row.isWithdrawn && 'opacity-50'
              )}
            >
              <td
                className={cn(
                  'px-4 py-2.5 font-sans font-bold',
                  qualifySlots > 0 && idx < qualifySlots ? 'text-ember-500' : 'text-court-cream/60'
                )}
              >
                {String(idx + 1).padStart(2, '0')}
              </td>
              <td className="w-full max-w-0 px-2 py-2.5 font-sans text-[13px] font-semibold text-court-cream">
                <span className="flex items-center gap-1.5">
                  <span className="truncate">{row.name}</span>
                  {row.team && (
                    <span className="shrink-0 rounded-md bg-white/10 px-1.5 py-0.5 text-[11px] font-bold uppercase tracking-wide text-court-cream/60">
                      Team {row.team}
                    </span>
                  )}
                  {row.isWithdrawn && (
                    <>
                      <UserX className="size-3.5 text-danger" aria-hidden="true" />
                      <span className="sr-only"> (withdrawn)</span>
                    </>
                  )}
                </span>
              </td>
              <td className="px-2 py-2.5 text-center font-sans tabular-nums text-court-cream/60">{row.played}</td>
              <td className="px-2 py-2.5 text-center font-sans tabular-nums text-court-cream/60">
                {row.won}-{row.lost}
              </td>
              <td className="px-2 py-2.5 text-center font-sans font-bold tabular-nums text-court-cream">{row.points}</td>
              <td className="px-2 py-2.5 text-center">
                <DiffIndicator value={row.pointDiff} />
              </td>
            </motion.tr>
          ))}
        </tbody>
      </table>
      </div>
    </div>
  )
}

export function DiffIndicator({ value }: { value: number }) {
  if (value > 0)
    return (
      <span className="inline-flex items-center gap-0.5 tabular-nums text-success">
        <ArrowUp className="size-3" aria-hidden="true" />
        {value}
      </span>
    )
  if (value < 0)
    return (
      <span className="inline-flex items-center gap-0.5 tabular-nums text-danger">
        <ArrowDown className="size-3" aria-hidden="true" />
        {Math.abs(value)}
      </span>
    )
  return (
    <span className="inline-flex items-center gap-0.5 tabular-nums text-court-cream/60">
      <Minus className="size-3" aria-hidden="true" />
      0
    </span>
  )
}
