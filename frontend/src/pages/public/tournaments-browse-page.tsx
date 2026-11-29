import { useMemo } from 'react'
import { ChevronDown, Search, Trophy } from 'lucide-react'
import { usePublicTournaments } from '@/hooks/use-public'
import { useUrlParam } from '@/hooks/use-url-param'
import { PublicTournamentCard, PublicTournamentCardSkeleton } from '@/components/public/public-tournament-card'
import { EmptyState } from '@/components/ui/empty-state'
import { ErrorState } from '@/components/ui/error-state'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import type { TournamentFormat, TournamentStatus } from '@/types/api'

const formatOptions: Array<TournamentFormat | 'All'> = ['All', 'GROUP_KNOCKOUT', 'SWISS_KNOCKOUT', 'KNOCKOUT']
const statusOptions: Array<TournamentStatus | 'All'> = ['All', 'IN_PROGRESS', 'SCHEDULING', 'DRAFT', 'COMPLETED']
const statusLabel: Record<string, string> = {
  All: 'All',
  IN_PROGRESS: 'Live',
  SCHEDULING: 'Upcoming',
  DRAFT: 'Upcoming',
  COMPLETED: 'Completed',
}
const formatLabelShort: Record<string, string> = {
  All: 'All',
  GROUP_KNOCKOUT: 'Group + Knockout',
  SWISS_KNOCKOUT: 'Swiss + Knockout',
  KNOCKOUT: 'Knockout',
}

export function TournamentsBrowsePage() {
  const { data: tournaments, isLoading, isError, refetch } = usePublicTournaments()
  const [rawFormat, setRawFormat] = useUrlParam('format', 'All')
  const [rawStatus, setRawStatus] = useUrlParam('status', 'All')
  const [query, setQuery] = useUrlParam('q', '')
  const format = (formatOptions as string[]).includes(rawFormat) ? (rawFormat as TournamentFormat | 'All') : 'All'
  const status = (statusOptions as string[]).includes(rawStatus) ? (rawStatus as TournamentStatus | 'All') : 'All'

  const filtered = useMemo(
    () =>
      (tournaments ?? []).filter(
        (t) =>
          (format === 'All' || t.format === format) &&
          (status === 'All' || t.status === status) &&
          t.name.toLowerCase().includes(query.toLowerCase())
      ),
    [tournaments, format, status, query]
  )

  return (
    <div className="mx-auto max-w-[1400px] space-y-6">
      <div>
        <p className="font-mono text-[11px] uppercase tracking-[.2em] text-ember-500">Plan the season</p>
        <h1 className="mt-2 font-display text-3xl tracking-tight text-court-cream sm:text-4xl">Tournament calendar</h1>
        <p className="mt-2 max-w-xl text-sm leading-6 text-court-cream/60">
          Everything on court, from first serve to final point. Find the one you care about.
        </p>
      </div>

      <div className="flex flex-col gap-3 rounded-2xl border border-white/10 bg-ink-card p-3 md:flex-row">
        <label className="flex flex-1 items-center gap-2 rounded-xl bg-ink-card px-3 py-2.5 text-court-cream/60">
          <Search className="size-4" aria-hidden="true" />
          <span className="sr-only">Find a tournament</span>
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            aria-label="Find a tournament"
            className="w-full bg-transparent text-sm text-court-cream outline-none placeholder:text-court-cream/60"
            placeholder="Find a tournament"
          />
        </label>
        <div className="flex gap-2 overflow-x-auto">
          <FilterSelect
            label="Format"
            value={format}
            onChange={(v) => setRawFormat(v)}
            options={formatOptions}
            optionLabel={(v) => formatLabelShort[v]}
          />
          <FilterSelect
            label="Status"
            value={status}
            onChange={(v) => setRawStatus(v)}
            options={statusOptions}
            optionLabel={(v) => statusLabel[v]}
          />
        </div>
      </div>

      {isError && !tournaments ? null : isLoading ? (
        <Skeleton className="h-3 w-40" />
      ) : (
        <p className="font-mono text-[11px] uppercase tracking-[.16em] text-court-cream/60">
          {filtered.length} tournament{filtered.length === 1 ? '' : 's'} found
        </p>
      )}

      {isLoading ? (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 6 }).map((_, i) => (
            <PublicTournamentCardSkeleton key={i} />
          ))}
        </div>
      ) : isError && !tournaments ? (
        <ErrorState title="Couldn't load tournaments" description="Check your connection and try again." onRetry={() => refetch()} />
      ) : filtered.length === 0 ? (
        <EmptyState
          icon={Trophy}
          title="No tournaments in that frame."
          description={query ? `Nothing matched "${query}". Try a wider search.` : 'Try adjusting your filters to see the full season.'}
          action={
            <Button
              variant="outline"
              onClick={() => {
                setQuery('')
                setRawFormat('All')
                setRawStatus('All')
              }}
            >
              Reset filters
            </Button>
          }
        />
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {filtered.map((t, i) => (
            <PublicTournamentCard key={t.id} tournament={t} delayMs={(i % 6) * 40} />
          ))}
        </div>
      )}
    </div>
  )
}

function FilterSelect<T extends string>({
  label,
  value,
  onChange,
  options,
  optionLabel,
}: {
  label: string
  value: T
  onChange: (value: T) => void
  options: T[]
  optionLabel: (value: T) => string
}) {
  return (
    <label className="flex min-w-[130px] items-center gap-2 rounded-xl bg-ink-card px-3 py-2 text-[11px] font-bold text-court-cream/60">
      <span className="font-mono text-[11px] uppercase tracking-[.12em] text-court-cream/60">{label}</span>
      <select
        value={value}
        onChange={(e) => onChange(e.target.value as T)}
        className="w-full bg-ink-card text-xs font-bold text-court-cream outline-none"
      >
        {options.map((opt) => (
          <option value={opt} key={opt} className="bg-ink-card text-court-cream">
            {optionLabel(opt)}
          </option>
        ))}
      </select>
      <ChevronDown className="size-3.5 shrink-0" aria-hidden="true" />
    </label>
  )
}
