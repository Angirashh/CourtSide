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
        className="border-t border-white/10 bg-ink/96 backdrop-blur-sm"
        style={{ paddingBottom: 'env(safe-area-inset-bottom)' }}
        aria-label="Main navigation"
      >
        <div className="mx-auto grid max-w-3xl grid-cols-4">
          {publicNav.map((item) => {
            const showSignedOut = item.isProfile && !isPlayer
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  cn(
                    'flex h-[68px] flex-col items-center justify-center gap-1 font-sans text-[11px] font-bold uppercase tracking-wider transition-colors active:scale-[0.98]',
                    isActive ? 'text-ember-500' : showSignedOut ? 'text-court-cream' : 'text-court-cream/60'
                  )
                }
              >
                {({ isActive }) => (
                  <>
                    {/* Pill behind the icon on the active tab, sliding between tabs via a shared
                        layoutId instead of popping in/out -- same active-state language as the
                        sidebar nav above and the organiser shell. */}
                    <span className="relative flex size-8 items-center justify-center rounded-full">
                      {isActive && (
                        <motion.span
                          layoutId="public-bottom-nav-pill"
                          className="absolute inset-0 rounded-full bg-ember-500/15"
                          transition={{ type: 'spring', stiffness: 420, damping: 34 }}
                        />
                      )}
                      <item.icon className="relative z-base size-5" />
                      {showSignedOut && (
                        <span className="absolute -right-0.5 -top-0.5 z-base size-2.5 rounded-full bg-ember-500 ring-2 ring-ink" aria-hidden="true" />
                      )}
                    </span>
                    {showSignedOut ? 'Sign in' : item.label}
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
        <p className="mb-3 px-3 font-mono text-[11px] uppercase tracking-[.18em] text-cream-200/40">Navigate</p>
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
                    ? 'text-ink'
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
                      className="absolute inset-0 rounded-full bg-ember-500 shadow-sm"
                      transition={{ type: 'spring', stiffness: 420, damping: 34 }}
                    />
                  )}
                  <span className="relative z-base flex">
                    <item.icon className="size-6" />
                    {showSignedOut && (
                      <span
                        className={cn(
                          'absolute -right-0.5 -top-0.5 size-2.5 rounded-full ring-2',
                          isActive ? 'bg-ink ring-ember-500' : 'bg-ember-500 ring-navy-900'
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
    <header className="sticky top-0 z-nav flex h-16 items-center justify-between border-b border-white/10 bg-ink/96 px-4 backdrop-blur-sm sm:px-6 lg:h-[72px] lg:px-10">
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
