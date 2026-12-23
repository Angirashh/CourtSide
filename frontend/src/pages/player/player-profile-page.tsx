import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'
import { ArrowRight, CalendarDays, LogOut, MapPin, Pencil, Trophy } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { EmptyState } from '@/components/ui/empty-state'
import { ErrorState } from '@/components/ui/error-state'
import { FieldError, Label, PhoneInput } from '@/components/ui/input'
import { TournamentStatusBadge } from '@/components/ui/status-badge'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { GoogleSignInButton } from '@/components/auth/google-signin-button'
import { Badge } from '@/components/ui/badge'
import { InitialsAvatar } from '@/components/ui/avatar'
import { CareerStatsSection, CareerStatsSectionSkeleton } from '@/components/player/career-stats-section'
import { EditProfileDialog } from '@/components/player/edit-profile-dialog'
import { ProfileInfoNudge } from '@/components/player/profile-summary'
import { hasProfileInfo } from '@/lib/profile-meta'
import { PlayerHero, PlayerHeroSkeleton } from '@/components/player/player-hero'
import { SectionHeading } from '@/components/player/player-insights'
import { Skeleton } from '@/components/ui/skeleton'
import { useMyAthleteProfile } from '@/hooks/use-athletes'
import { useCompleteSignup, useGoogleAuth, useMyRegistrations } from '@/hooks/use-player-auth'
import { useOnlineStatus } from '@/hooks/use-online-status'
import { useSelfRegister } from '@/hooks/use-players'
import { usePublicTournaments } from '@/hooks/use-public'
import { useAuthStore } from '@/stores/auth-store'
import { extractErrorMessage } from '@/lib/api/client'
import { categoryMeta } from '@/lib/tournament-category'
import { formatPlainDate } from '@/lib/utils'
import type { PublicTournamentSummary } from '@/types/api'

const PHONE_RE = /^[6-9]\d{9}$/

export function PlayerProfilePage() {
  const user = useAuthStore((s) => s.user)
  const isPlayer = user?.role === 'PLAYER'

  return <div className="mx-auto max-w-3xl">{isPlayer ? <LoggedInView /> : <LoggedOutView />}</div>
}

// =====================================================================
// LOGGED OUT: GOOGLE SIGN-IN
// =====================================================================
function LoggedOutView() {
  const setSession = useAuthStore((s) => s.setSession)
  const [pendingSignup, setPendingSignup] = useState<{ signupToken: string; name: string | null } | null>(null)
  const [phone, setPhone] = useState('')
  const [phoneError, setPhoneError] = useState<string | null>(null)
  const googleAuth = useGoogleAuth()
  const completeSignup = useCompleteSignup()
  const phoneInputRef = useRef<HTMLInputElement>(null)

  // Autofocus only where a hardware keyboard means it won't pop a mobile virtual keyboard
  // and jump the viewport the instant this step appears.
  useEffect(() => {
    if (pendingSignup && window.matchMedia('(min-width: 640px)').matches) {
      phoneInputRef.current?.focus()
    }
  }, [pendingSignup])

  function handleCredential(idToken: string) {
    googleAuth.mutate(idToken, {
      onSuccess: (res) => {
        if (res.account_exists && res.session) {
          setSession(res.session)
          toast.success('Welcome back!')
        } else if (res.signup_token) {
          setPendingSignup({ signupToken: res.signup_token, name: res.name })
        }
      },
      onError: (err) => toast.error(extractErrorMessage(err)),
    })
  }

  return (
    <div className="py-6">
      <div className="mb-8 text-center">
        <h1 className="font-display text-3xl tracking-tight text-court-cream sm:text-4xl">My profile</h1>
        <p className="mt-1.5 text-sm text-court-cream/60">Sign in with Google to register for tournaments and track your fixtures.</p>
      </div>

      <Card className="mx-auto max-w-md p-8">
        {!pendingSignup ? (
          <div className="flex flex-col items-center gap-4">
            <GoogleSignInButton onCredential={handleCredential} disabled={googleAuth.isPending} />
          </div>
        ) : (
          <form
            className="flex flex-col gap-4"
            onSubmit={(e) => {
              e.preventDefault()
              if (!PHONE_RE.test(phone)) {
                setPhoneError('Enter a valid 10-digit mobile number')
                return
              }
              setPhoneError(null)
              completeSignup.mutate(
                { signupToken: pendingSignup.signupToken, phone },
                {
                  onSuccess: (res) =>
                    toast.success(
                      res.claimed_existing_record
                        ? 'Welcome! We found you on an existing tournament roster and linked your account.'
                        : 'Welcome!'
                    ),
                  onError: (err) => toast.error(extractErrorMessage(err)),
                }
              )
            }}
          >
            <p className="text-center text-sm text-court-cream/60">
              Hey {pendingSignup.name ?? 'there'} — one last thing. What’s your phone number?
            </p>
            <div className="space-y-1.5">
              <Label htmlFor="player-phone">Phone number</Label>
              <PhoneInput
                id="player-phone"
                ref={phoneInputRef}
                value={phone}
                onChange={(e) => {
                  setPhone(e.target.value)
                  setPhoneError(null)
                }}
              />
              <FieldError>{phoneError ?? undefined}</FieldError>
            </div>
            <Button type="submit" className="w-full" loading={completeSignup.isPending}>
              Create account
            </Button>
          </form>
        )}
      </Card>
    </div>
  )
}

// =====================================================================
// LOGGED IN: MY REGISTRATIONS + BROWSE TO JOIN
// =====================================================================
function LoggedInView() {
  const user = useAuthStore((s) => s.user)
  const clearSession = useAuthStore((s) => s.clearSession)
  const { data: registrations, isLoading, isError: registrationsError, refetch: refetchRegistrations } = useMyRegistrations(true)
  const { data: tournaments, isLoading: tournamentsLoading, isError: tournamentsError, refetch: refetchTournaments } = usePublicTournaments()
  const { data: athleteProfile, isLoading: athleteLoading, isError: athleteError, refetch: refetchAthlete } = useMyAthleteProfile(true)
  const [editingProfile, setEditingProfile] = useState(false)

  const registeredIds = new Set((registrations ?? []).map((r) => r.tournament_id))
  const joinable = (tournaments ?? []).filter(
    (t) => (t.status === 'DRAFT' || t.status === 'SCHEDULING') && !registeredIds.has(t.id)
  )
  const upcomingRegistrations = (registrations ?? []).filter((r) => r.tournament_status !== 'COMPLETED')
  // tournament_status is the source of truth for "did this actually finish" -- final_placement/
  // points_earned are both legitimately null/0 for formats with no podium (e.g. TEAM_FRIENDLY)
  // or tournaments completed before points were being tracked, so they can't be used as a proxy.
  const completedHistory = (athleteProfile?.history ?? []).filter((h) => h.tournament_status === 'COMPLETED')
  const categoriesPresent = (athleteProfile?.stats_by_category ?? []).filter((s) => s.tournaments_played > 0)

  const heroActions = (
    <>
      <button
        onClick={() => setEditingProfile(true)}
        className="flex size-10 items-center justify-center rounded-full bg-white/10 text-court-cream/70 transition-colors hover:bg-white/15 hover:text-court-cream active:scale-95"
        aria-label="Edit profile"
        title="Edit profile"
      >
        <Pencil className="size-4" />
      </button>
      <button
        onClick={clearSession}
        className="flex size-10 items-center justify-center rounded-full bg-white/10 text-court-cream/70 transition-colors hover:bg-white/15 hover:text-court-cream active:scale-95"
        aria-label="Log out"
        title="Log out"
      >
        <LogOut className="size-4" />
      </button>
    </>
  )

  return (
    <div className="space-y-8 py-6">
      {athleteLoading ? (
        <PlayerHeroSkeleton />
      ) : athleteProfile ? (
        <PlayerHero
          profile={athleteProfile}
          actions={heroActions}
          subtitle={
            <p className="mt-1 flex items-center gap-1.5 truncate text-sm text-court-cream/60">
              {athleteProfile.club_or_city ? (
                <>
                  <MapPin className="size-3.5 shrink-0" aria-hidden="true" /> {athleteProfile.club_or_city}
                </>
              ) : (
                user?.email
              )}
            </p>
          }
          footer={!hasProfileInfo(athleteProfile) ? <ProfileInfoNudge onEdit={() => setEditingProfile(true)} /> : undefined}
        />
      ) : (
        <div className="flex items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-3">
            {user && <InitialsAvatar name={user.name} seed={user.id} size="lg" />}
            <h1 className="truncate font-display text-2xl tracking-tight text-court-cream sm:text-3xl">Hey, {user?.name}</h1>
          </div>
          {heroActions}
        </div>
      )}
      {athleteProfile && <EditProfileDialog profile={athleteProfile} open={editingProfile} onOpenChange={setEditingProfile} />}

      {/* Up next first -- the one thing on this page a player can act on today. */}
      {(isLoading || registrationsError || upcomingRegistrations.length > 0) && (
        <section>
          <SectionHeading title="Up next" hint={upcomingRegistrations.length ? `${upcomingRegistrations.length} registered` : undefined} />
          {isLoading ? (
            <div className="grid gap-3 sm:grid-cols-2">
              <TournamentCardSkeleton />
            </div>
          ) : registrationsError && !registrations ? (
            <ErrorState title="Couldn't load your registrations" description="Check your connection and try again." onRetry={() => refetchRegistrations()} />
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              {upcomingRegistrations.map((r) => (
                <Link key={r.player_id} to={`/tournaments/${r.tournament_id}`} className="block active:scale-[0.98]">
                  <Card className="p-4 transition-shadow hover:shadow-md">
                    <div className="flex items-center justify-between gap-2">
                      <p className="min-w-0 truncate font-display text-base text-court-cream">{r.tournament_name}</p>
                      <TournamentStatusBadge status={r.tournament_status} />
                    </div>
                    <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-court-cream/60">
                      {r.venue && (
                        <span className="flex items-center gap-1.5">
                          <MapPin className="size-3.5" /> {r.venue}
                        </span>
                      )}
                      {r.tournament_date && (
                        <span className="flex items-center gap-1.5">
                          <CalendarDays className="size-3.5" /> {formatPlainDate(r.tournament_date)}
                        </span>
                      )}
                    </div>
                    {r.is_withdrawn && <p className="mt-2 text-xs font-semibold text-danger">You’ve withdrawn</p>}
                  </Card>
                </Link>
              ))}
            </div>
          )}
        </section>
      )}

      {athleteLoading ? (
        <CareerStatsSectionSkeleton />
      ) : athleteError && !athleteProfile ? (
        <ErrorState title="Couldn't load your stats" description="Check your connection and try again." onRetry={() => refetchAthlete()} />
      ) : athleteProfile && athleteProfile.tournaments_played > 0 ? (
        <Tabs defaultValue="ALL">
          {categoriesPresent.length > 1 && (
            <TabsList className="mb-6">
              <TabsTrigger value="ALL">All</TabsTrigger>
              {categoriesPresent.map((s) => (
                <TabsTrigger key={s.category ?? 'UNCATEGORIZED'} value={s.category ?? 'UNCATEGORIZED'}>
                  {s.category ? categoryMeta[s.category].label : 'Other'}
                </TabsTrigger>
              ))}
            </TabsList>
          )}

          <TabsContent value="ALL">
            <CareerStatsSection stats={athleteProfile} history={completedHistory} perspective="self" />
          </TabsContent>
          {categoriesPresent.map((s) => (
            <TabsContent key={s.category ?? 'UNCATEGORIZED'} value={s.category ?? 'UNCATEGORIZED'}>
              <CareerStatsSection stats={s} history={completedHistory.filter((h) => h.category === s.category)} perspective="self" />
            </TabsContent>
          ))}
        </Tabs>
      ) : (
        <EmptyState
          icon={Trophy}
          title="Your stats start with your first tournament"
          description="Once you've played one, you'll see your form, win rate, rivals and trophy cabinet here."
        />
      )}

      <section>
        <SectionHeading title="Tournaments you can join" />
        {tournamentsLoading ? (
          <div className="grid gap-3 sm:grid-cols-2">
            <TournamentCardSkeleton />
            <TournamentCardSkeleton />
          </div>
        ) : tournamentsError && !tournaments ? (
          <ErrorState title="Couldn't load open tournaments" description="Check your connection and try again." onRetry={() => refetchTournaments()} />
        ) : joinable.length === 0 ? (
          <EmptyState icon={Trophy} title="Nothing open right now" description="Check back once a new tournament opens registration." />
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            {joinable.map((t) => (
              <JoinableTournamentCard key={t.id} tournament={t} />
            ))}
          </div>
        )}
      </section>
    </div>
  )
}

function TournamentCardSkeleton() {
  return (
    <Card className="p-4">
      <Skeleton className="h-5 w-2/3" />
      <div className="mt-2 flex gap-4">
        <Skeleton className="h-3 w-20" />
        <Skeleton className="h-3 w-20" />
      </div>
      <Skeleton className="mt-3 h-8 w-full rounded-xl" />
    </Card>
  )
}

function JoinableTournamentCard({ tournament }: { tournament: PublicTournamentSummary }) {
  const selfRegister = useSelfRegister(tournament.id)
  const online = useOnlineStatus()

  return (
    <Card className="p-4">
      <p className="truncate font-display text-base text-court-cream">{tournament.name}</p>
      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-court-cream/60">
        <span className="flex items-center gap-1.5">
          <MapPin className="size-3.5" /> {tournament.venue ?? 'Venue TBD'}
        </span>
        {tournament.tournament_date && (
          <span className="flex items-center gap-1.5">
            <CalendarDays className="size-3.5" /> {formatPlainDate(tournament.tournament_date)}
          </span>
        )}
      </div>
      {tournament.registration_status === 'OPEN' ? (
        <Button
          className="mt-3 w-full"
          size="sm"
          loading={selfRegister.isPending}
          disabled={!online}
          onClick={() =>
            selfRegister.mutate(undefined, {
              onSuccess: () => toast.success('Registered! See you on court.'),
              onError: (err) => toast.error(extractErrorMessage(err)),
            })
          }
        >
          {online ? <>Register <ArrowRight className="size-3.5" /></> : "Offline — can't register"}
        </Button>
      ) : (
        <Badge variant="neutral" className="mt-3 w-full justify-center py-2">
          {tournament.registration_status === 'CLOSED' ? 'Registrations are closed' : 'Registrations will open soon'}
        </Badge>
      )}
    </Card>
  )
}
