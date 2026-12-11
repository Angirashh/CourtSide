import axios from 'axios'
import { useParams } from 'react-router-dom'
import { Trophy, UserX } from 'lucide-react'
import { EmptyState } from '@/components/ui/empty-state'
import { ErrorState } from '@/components/ui/error-state'
import { CareerStatsSection, CareerStatsSectionSkeleton } from '@/components/player/career-stats-section'
import { PlayerHero, PlayerHeroSkeleton } from '@/components/player/player-hero'
import { usePublicAthleteProfile } from '@/hooks/use-athletes'

export function PublicPlayerProfilePage() {
  const { id } = useParams<{ id: string }>()
  const { data: profile, isLoading, isError, error, refetch } = usePublicAthleteProfile(id)

  if (isLoading) {
    return (
      <div className="mx-auto max-w-3xl space-y-8 py-6">
        <PlayerHeroSkeleton />
        <CareerStatsSectionSkeleton />
      </div>
    )
  }

  if (isError && !profile && !(axios.isAxiosError(error) && error.response?.status === 404)) {
    return (
      <div className="mx-auto max-w-3xl py-6">
        <ErrorState description="Check your connection and try again." onRetry={() => refetch()} />
      </div>
    )
  }

  if (isError || !profile) {
    return (
      <div className="mx-auto max-w-3xl py-6">
        <EmptyState icon={UserX} title="Athlete not found" description="This profile doesn't exist or may have been removed." />
      </div>
    )
  }

  const completedHistory = profile.history.filter((h) => h.tournament_status === 'COMPLETED')

  return (
    <div className="mx-auto max-w-3xl space-y-8 py-6">
      <PlayerHero profile={profile} />
      {profile.tournaments_played > 0 ? (
        <CareerStatsSection stats={profile} history={completedHistory} perspective="public" />
      ) : (
        <EmptyState icon={Trophy} title="No tournaments yet" description={`${profile.name.split(' ')[0]}'s stats will show up after their first tournament.`} />
      )}
    </div>
  )
}
