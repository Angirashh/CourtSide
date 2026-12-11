import type { ReactNode } from 'react'
import { Flame, MapPin } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { InitialsAvatar } from '@/components/ui/avatar'
import { Skeleton, SkeletonCircle } from '@/components/ui/skeleton'
import { dominantHandMeta, genderMeta, preferredFormatMeta } from '@/lib/profile-meta'
import { cn } from '@/lib/utils'
import type { MyAthleteProfile } from '@/types/api'

/** The "player card" at the top of both the player's own profile and the public profile:
    identity, playing-style chips, bio, and a four-up headline stat strip. `actions` is the
    top-right slot (edit/log out on the player's own page). */
export function PlayerHero({
  profile,
  subtitle,
  actions,
  footer,
}: {
  profile: MyAthleteProfile
  subtitle?: ReactNode
  actions?: ReactNode
  footer?: ReactNode
}) {
  const genderInfo = profile.gender ? genderMeta[profile.gender] : null
  const handInfo = profile.dominant_hand ? dominantHandMeta[profile.dominant_hand] : null
  const insights = profile.insights
  const hasPlayed = profile.tournaments_played > 0

  return (
    <section className="relative animate-fade-up overflow-hidden rounded-2xl border border-ember-500/25 bg-ink-feature shadow-md">
      {/* Soft ember glow behind the avatar -- the one decorative flourish on the page. */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -left-16 -top-24 size-64 rounded-full bg-ember-500/20 blur-3xl"
      />
      <div className="relative p-5 sm:p-6">
        <div className="flex items-start gap-4">
          <InitialsAvatar name={profile.name} seed={profile.id} size="lg" className="ring-2 ring-ember-500/40 ring-offset-2 ring-offset-ink-feature" />
          <div className="min-w-0 flex-1 pt-0.5">
            <h1 className="line-clamp-2 break-words font-display text-2xl leading-tight tracking-tight text-court-cream sm:text-3xl">{profile.name}</h1>
            {subtitle ?? (
              profile.club_or_city && (
                <p className="mt-1 flex items-center gap-1.5 truncate text-sm text-court-cream/60">
                  <MapPin className="size-3.5 shrink-0" aria-hidden="true" /> {profile.club_or_city}
                </p>
              )
            )}
          </div>
          {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
        </div>

        {(genderInfo || handInfo || profile.preferred_formats.length > 0) && (
          <div className="mt-4 flex flex-wrap gap-2">
            {handInfo && (
              <Badge variant="outline" className="gap-1.5">
                <handInfo.icon className={cn('size-3.5', handInfo.iconClassName)} aria-hidden="true" /> {handInfo.label}
              </Badge>
            )}
            {profile.preferred_formats.map((format) => {
              const meta = preferredFormatMeta[format]
              return (
                <Badge key={format} variant="outline" className="gap-1.5">
                  <meta.icon className="size-3.5" aria-hidden="true" /> {meta.label}
                </Badge>
              )
            })}
            {genderInfo && (
              <Badge variant="outline" className="gap-1.5">
                <genderInfo.icon className="size-3.5" aria-hidden="true" /> {genderInfo.label}
              </Badge>
            )}
          </div>
        )}

        {profile.bio && <p className="mt-3 text-sm leading-relaxed text-court-cream/70">{profile.bio}</p>}

        {hasPlayed && (
          <dl className="mt-5 grid grid-cols-4 divide-x divide-white/10 rounded-xl border border-white/10 bg-white/[0.03] py-3">
            <HeroStat label="Win rate" value={`${Math.round(profile.win_rate_percentage)}%`} />
            <HeroStat label="Matches" value={profile.matches_played} />
            <HeroStat label={insights?.titles === 1 ? 'Title' : 'Titles'} value={insights?.titles ?? '—'} />
            <StreakStat kind={insights?.current_streak_kind ?? null} length={insights?.current_streak_length ?? 0} />
          </dl>
        )}

        {footer && <div className="mt-4">{footer}</div>}
      </div>
    </section>
  )
}

function HeroStat({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col items-center px-1 text-center">
      <dd className="font-display text-xl tabular-nums leading-none text-court-cream sm:text-2xl">{value}</dd>
      <dt className="mt-1.5 truncate text-[11px] font-semibold text-court-cream/60 sm:text-xs">{label}</dt>
    </div>
  )
}

function StreakStat({ kind, length }: { kind: 'W' | 'L' | null; length: number }) {
  const hot = kind === 'W' && length >= 2
  return (
    <div className="flex min-w-0 flex-col items-center px-1 text-center">
      <dd
        className={cn(
          'flex items-center gap-1 font-display text-xl tabular-nums leading-none sm:text-2xl',
          kind === 'W' ? 'text-ember-400' : 'text-court-cream'
        )}
        aria-label={kind ? `${length} ${kind === 'W' ? 'win' : 'loss'}${length === 1 ? '' : kind === 'W' ? 's' : 'es'} in a row` : 'No streak'}
      >
        {hot && <Flame className="size-4 shrink-0 sm:size-5" aria-hidden="true" />}
        {kind ? `${kind}${length}` : '—'}
      </dd>
      <dt className="mt-1.5 truncate text-[11px] font-semibold text-court-cream/60 sm:text-xs">Streak</dt>
    </div>
  )
}

export function PlayerHeroSkeleton() {
  return (
    <div className="rounded-2xl border border-white/10 bg-ink-card p-5 sm:p-6" aria-busy="true">
      <div className="flex items-start gap-4">
        <SkeletonCircle className="size-16" />
        <div className="flex-1 space-y-2 pt-1">
          <Skeleton className="h-6 w-40" />
          <Skeleton className="h-4 w-28" />
        </div>
      </div>
      <div className="mt-4 flex gap-2">
        <Skeleton className="h-6 w-24 rounded-full" />
        <Skeleton className="h-6 w-20 rounded-full" />
      </div>
      <Skeleton className="mt-5 h-16 w-full rounded-xl" />
    </div>
  )
}
