import { useRef } from 'react'
import { Link, NavLink, Outlet } from 'react-router-dom'
import { motion } from 'framer-motion'
import { Info, LayoutGrid, Trophy, UserCog, UserRound } from 'lucide-react'
import { usePublicTournaments } from '@/hooks/use-public'
import { useScrollToTop } from '@/hooks/use-scroll-to-top'
import { BrandMark, BrandWatermark, BrandWordmark } from '@/components/brand/logo'
import { StickyNextMatchBar } from '@/components/public/sticky-next-match-bar'
import { OfflineBanner } from '@/components/ui/offline-banner'
import { HighContrastToggle } from '@/components/ui/high-contrast-toggle'
import { SkipToContent } from '@/components/ui/skip-to-content'
import { useAuthStore } from '@/stores/auth-store'
import { cn } from '@/lib/utils'

const publicNav = [
  { to: '/', label: 'Overview', icon: LayoutGrid, end: true },
  { to: '/tournaments', label: 'Tournaments', icon: Trophy, end: false },
  { to: '/about', label: 'About', icon: Info, end: false },
  { to: '/players', label: 'My profile', icon: UserRound, end: false, isProfile: true },
]

export function PublicShell() {
  const scrollRef = useRef<HTMLDivElement>(null)
  useScrollToTop(scrollRef)

  return (
    // Pinned to the viewport (not normal document flow) so `body` itself never has
    // anything to scroll — all scrolling happens in the inner pane below. That keeps
    // the elastic rubber-band bounce (nice to keep!) while stopping it from ever
    // dragging our `position: fixed` sidebar/bottom-nav chrome along with it.
    <div className="fixed inset-0 bg-paper text-court-cream">
      <SkipToContent />
      <Sidebar />
      <div
        ref={scrollRef}
        className="h-full overflow-y-auto overscroll-contain pb-[calc(4rem+env(safe-area-inset-bottom))] lg:pb-0 lg:pl-64"
        style={{ WebkitOverflowScrolling: 'touch' }}
      >
        <Topbar />
        <StickyNextMatchBar />
        <main id="main-content" className="px-4 py-7 sm:px-6 lg:px-10 lg:py-9">
          <Outlet />
        </main>
        <Footer />
      </div>
      <BottomNav />
    </div>
  )
}

function BottomNav() {
  const isPlayer = useAuthStore((s) => s.user?.role === 'PLAYER')

  return (
    <div className="fixed inset-x-0 bottom-0 z-nav flex flex-col lg:hidden">
      <OfflineBanner />
      <nav
        className="nav-glass border-t border-white/15 py-2"
        style={{ paddingBottom: 'max(0.5rem, env(safe-area-inset-bottom))' }}
        aria-label="Main navigation"
      >
        <div className="mx-auto flex max-w-3xl items-center justify-around px-1">
          {publicNav.map((item) => {
            const showSignedOut = item.isProfile && !isPlayer
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  cn(
                    'relative flex w-22 flex-col items-center gap-1 rounded-full py-1.5 text-[11px] font-semibold transition-colors active:scale-[0.98]',
                    isActive ? 'text-court-cream' : showSignedOut ? 'text-court-cream' : 'text-court-cream/60'
                  )
                }
              >
                {({ isActive }) => (
                  <>
                    {/* Shared pill wrapping both icon and label, matching AppShell's organiser bottom nav. */}
                    {isActive && (
                      <motion.span
                        layoutId="public-bottom-nav-pill"
                        className="nav-pill-glass absolute inset-0 rounded-full"
                        transition={{ type: 'spring', stiffness: 420, damping: 34 }}
                      />
                    )}
                    <span className="relative z-base flex items-center justify-center">
                      <item.icon className={cn('size-5', isActive && 'text-ember-500')} />
                      {showSignedOut && (
                        <span className="absolute -right-1 -top-0.5 size-2 rounded-full bg-ember-500 ring-2 ring-ink" aria-hidden="true" />
                      )}
                    </span>
                    <span className="relative z-base whitespace-nowrap">{showSignedOut ? 'Sign in' : item.label}</span>
                  </>
                )}
              </NavLink>
            )
          })}
        </div>
      </nav>
    </div>
  )
}

function Footer() {
  const columns = [
    {
      title: 'Explore',
      links: [
        { label: 'Tournaments', to: '/tournaments' },
        { label: 'Categories', to: '/tournaments' },
      ],
    },
    {
      title: 'Company',
      links: [
        { label: 'About', to: '/about' },
        { label: 'Contact', to: '/about' },
        { label: 'Privacy', to: '/privacy' },
      ],
    },
  ]

  return (
    <footer className="bg-ink-deep px-4 py-10 text-cream-50 sm:px-6 lg:px-10">
      <div className="flex flex-col justify-between gap-10 lg:flex-row lg:gap-8">
        <div className="relative max-w-sm">
          <BrandWatermark size={140} className="-left-6 -top-10" />
          <BrandWordmark size={30} className="-ml-1.5" />
          <p className="mt-4 text-sm leading-relaxed text-court-cream/60">
            The home for tournaments across corporates, colleges and juniors. Every bracket, every route, one place
            to run it from.
          </p>
        </div>

        <div className="grid grid-cols-2 gap-8 lg:gap-16">
          {columns.map((col) => (
            <div key={col.title}>
              <p className="text-sm font-bold text-cream-50">{col.title}</p>
              <ul className="mt-3 space-y-2.5">
                {col.links.map((link) => (
                  <li key={link.label}>
                    <Link to={link.to} className="text-sm text-court-cream/60 underline transition-colors hover:text-cream-50">
                      {link.label}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </div>

      <div className="mt-9 border-t border-white/10 pt-6">
        <p className="text-xs text-court-cream/60">© {new Date().getFullYear()} Courtside. All rights reserved.</p>
      </div>
    </footer>
  )
}

function Sidebar() {
  const isPlayer = useAuthStore((s) => s.user?.role === 'PLAYER')

  return (
    <aside className="fixed inset-y-0 left-0 z-nav hidden w-64 flex-col bg-navy-900 px-5 py-6 text-cream-50 lg:flex">
      <div className="flex items-center justify-between gap-2">
        <Brand />
        <HighContrastToggle />
      </div>

      <nav className="mt-12 flex flex-1 flex-col gap-1" aria-label="Sidebar navigation">
        <p className="mb-3 px-3 font-mono text-[11px] uppercase tracking-[.18em] text-cream-200/60">Navigate</p>
        {publicNav.map((item) => {
          const showSignedOut = item.isProfile && !isPlayer
          return (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) =>
                cn(
                  'relative flex items-center gap-3 rounded-full px-3.5 py-2.5 text-sm font-semibold transition-colors',
                  isActive
                    ? 'text-court-cream'
                    : showSignedOut
                      ? 'text-cream-50 hover:bg-navy-800'
                      : 'text-cream-200/80 hover:bg-navy-800 hover:text-cream-50'
                )
              }
            >
              {({ isActive }) => (
                <>
                  {isActive && (
                    <motion.span
                      layoutId="public-sidebar-pill"
                      className="nav-pill-glass absolute inset-0 rounded-full"
                      transition={{ type: 'spring', stiffness: 420, damping: 34 }}
                    />
                  )}
                  <span className="relative z-base flex">
                    <item.icon className={cn('size-6', isActive && 'text-ember-500')} />
                    {showSignedOut && (
                      <span
                        className={cn(
                          'absolute -right-0.5 -top-0.5 size-2.5 rounded-full bg-ember-500 ring-2',
                          isActive ? 'ring-ink-card' : 'ring-navy-900'
                        )}
                        aria-hidden="true"
                      />
                    )}
                  </span>
                  <span className="relative z-base">{showSignedOut ? 'Sign in' : item.label}</span>
                </>
              )}
            </NavLink>
          )
        })}
      </nav>
    </aside>
  )
}

function Topbar() {
  const { data: tournaments } = usePublicTournaments()
  const liveCount = (tournaments ?? []).filter((t) => t.status === 'IN_PROGRESS').length

  return (
    <header className="nav-glass sticky top-0 z-nav flex h-16 items-center justify-between border-b border-white/15 px-4 sm:px-6 lg:h-[72px] lg:px-10">
      <NavLink to="/" className="flex items-end lg:hidden" aria-label="Courtside home">
        <BrandMark />
        <BrandWordmark size={26} className="-ml-2.5" />
      </NavLink>
      <div className="hidden items-end lg:flex">
        <BrandMark />
        <BrandWordmark size={26} className="-ml-2.5" />
      </div>

      <div className="flex items-center gap-3">
        <HighContrastToggle />
        {liveCount > 0 && (
          <div className="flex items-center gap-1.5 text-xs font-bold text-signal">
            <span className="relative flex size-2">
              <span className="absolute inline-flex size-full animate-ping rounded-full bg-signal opacity-60 motion-reduce:animate-none" />
              <span className="relative inline-flex size-2 rounded-full bg-signal" />
            </span>
            <span className="font-sans uppercase tracking-wide">
              {liveCount} Live
            </span>
          </div>
        )}
        <Link
          to="/login?role=operator"
          className="inline-flex items-center gap-2 border border-white/15 bg-white/5 px-3.5 py-2 font-sans text-xs font-bold text-court-cream transition hover:border-signal"
        >
          <UserCog className="size-4" aria-hidden="true" />
          <span className="hidden sm:inline">Join as operator</span>
        </Link>
      </div>
    </header>
  )
}

function Brand() {
  return (
    <NavLink to="/" className="flex items-end">
      <BrandMark />
      <BrandWordmark size={26} className="-ml-2.5" />
    </NavLink>
  )
}
