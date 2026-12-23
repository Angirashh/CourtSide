import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import { motion } from 'framer-motion'
import { LogOut, PlusCircle, Trophy, User as UserIcon } from 'lucide-react'
import { useAuthStore } from '@/stores/auth-store'
import { useScrollToTop } from '@/hooks/use-scroll-to-top'
import { BrandMark, BrandWordmark } from '@/components/brand/logo'
import { cn, initials } from '@/lib/utils'
import { OrganiserApprovalsBell } from './organiser-approvals-bell'
import { SkipToContent } from '@/components/ui/skip-to-content'
import { OfflineBanner } from '@/components/ui/offline-banner'
import { HighContrastToggle } from '@/components/ui/high-contrast-toggle'

const organiserNav = [
  { to: '/organiser', label: 'Tournaments', icon: Trophy, end: true },
  { to: '/organiser/new', label: 'Create', icon: PlusCircle, end: false },
]

export function AppShell() {
  const user = useAuthStore((s) => s.user)
  const clearSession = useAuthStore((s) => s.clearSession)
  const navigate = useNavigate()
  useScrollToTop()

  function handleLogout() {
    clearSession()
    navigate('/login', { replace: true })
  }

  return (
    <div className="min-h-svh bg-paper text-court-cream">
      <SkipToContent />
      {/* Desktop sidebar */}
      <div className="hidden lg:fixed lg:inset-y-0 lg:left-0 lg:z-nav lg:flex lg:w-64 lg:flex-col">
        <div className="flex grow flex-col gap-y-6 bg-atmosphere px-6 py-8">
          <div className="flex items-center justify-between gap-2">
            <Brand />
            <div className="flex items-center gap-1.5">
              <HighContrastToggle />
              <OrganiserApprovalsBell />
            </div>
          </div>
          <nav aria-label="Main navigation" className="flex flex-1 flex-col gap-1">
            {organiserNav.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  cn(
                    'relative flex items-center gap-3 rounded-full px-3.5 py-2.5 text-sm font-semibold transition-colors',
                    isActive ? 'text-court-cream' : 'text-cream-200/80 hover:bg-white/10 hover:text-cream-50'
                  )
                }
              >
                {({ isActive }) => (
                  <>
                    {isActive && (
                      <motion.span
                        layoutId="organiser-sidebar-pill"
                        className="nav-pill-glass absolute inset-0 rounded-full"
                        transition={{ type: 'spring', stiffness: 420, damping: 34 }}
                      />
                    )}
                    <item.icon className={cn('relative z-base size-6', isActive && 'text-ember-500')} />
                    <span className="relative z-base">{item.label}</span>
                  </>
                )}
              </NavLink>
            ))}
          </nav>
          <UserFooter name={user?.name} role={user?.role} onLogout={handleLogout} />
        </div>
      </div>

      {/* Mobile top bar */}
      <header className="nav-glass sticky top-0 z-nav flex items-center justify-between border-b border-white/15 px-4 py-3 lg:hidden">
        <Brand compact />
        <div className="flex items-center gap-2">
          <HighContrastToggle />
          <OrganiserApprovalsBell compact />
          <button
            onClick={handleLogout}
            className="flex size-11 items-center justify-center rounded-full bg-white/10 text-court-cream/60 active:scale-95"
            aria-label="Log out"
          >
            <LogOut className="size-4" />
          </button>
        </div>
      </header>

      <main id="main-content" className="pb-24 lg:pb-10 lg:pl-64">
        <div className="mx-auto max-w-6xl px-4 py-6 sm:px-6 lg:px-10 lg:py-10">
          <Outlet />
        </div>
      </main>

      {/* Mobile bottom nav */}
      <div className="fixed inset-x-0 bottom-0 z-nav flex flex-col lg:hidden">
        <OfflineBanner />
        <nav
          aria-label="Main navigation"
          className="nav-glass flex items-center justify-around border-t border-white/15 py-2"
          style={{ paddingBottom: 'max(0.5rem, env(safe-area-inset-bottom))' }}
        >
          {organiserNav.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) =>
                cn(
                  'relative flex w-22 flex-col items-center gap-1 rounded-full py-1.5 text-[11px] font-semibold transition-colors',
                  isActive ? 'text-court-cream' : 'text-court-cream/60'
                )
              }
            >
              {({ isActive }) => (
                <>
                  {isActive && (
                    <motion.span
                      layoutId="organiser-bottom-nav-pill"
                      className="nav-pill-glass absolute inset-0 rounded-full"
                      transition={{ type: 'spring', stiffness: 420, damping: 34 }}
                    />
                  )}
                  <item.icon className={cn('relative z-base size-5', isActive && 'text-ember-500')} />
                  <span className="relative z-base whitespace-nowrap">{item.label}</span>
                </>
              )}
            </NavLink>
          ))}
        </nav>
      </div>
    </div>
  )
}

function Brand({ compact }: { compact?: boolean }) {
  return (
    <div>
      <div className="flex items-end">
        <BrandMark size={compact ? 32 : 36} />
        <BrandWordmark size={compact ? 23 : 26} className="-ml-2.5" />
      </div>
      {!compact && <p className="mt-1 text-[11px] tracking-wide text-cream-200/70">Tournament Organiser</p>}
    </div>
  )
}

function UserFooter({ name, role, onLogout }: { name?: string; role?: string; onLogout: () => void }) {
  return (
    <div className="flex items-center gap-3 rounded-xl bg-white/[0.06] p-3">
      <div className="flex size-9 shrink-0 items-center justify-center rounded-full bg-ember-500/90 text-sm font-bold text-ink">
        {name ? initials(name) : <UserIcon className="size-4" />}
      </div>
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-semibold text-cream-50">{name ?? 'Organiser'}</p>
        <p className="text-[11px] uppercase tracking-wide text-cream-200/60">{role}</p>
      </div>
      <button
        onClick={onLogout}
        className="flex size-11 items-center justify-center rounded-full text-cream-200/70 transition-colors hover:bg-white/10 hover:text-cream-50"
        aria-label="Log out"
      >
        <LogOut className="size-4" />
      </button>
    </div>
  )
}
