import { Outlet, useNavigate } from 'react-router-dom'
import { LogOut } from 'lucide-react'
import { useAuthStore } from '@/stores/auth-store'
import { useScrollToTop } from '@/hooks/use-scroll-to-top'
import { BrandMark, BrandWordmark } from '@/components/brand/logo'
import { OfflineBanner } from '@/components/ui/offline-banner'
import { HighContrastToggle } from '@/components/ui/high-contrast-toggle'
import { SkipToContent } from '@/components/ui/skip-to-content'

export function OperatorShell() {
  const user = useAuthStore((s) => s.user)
  const clearSession = useAuthStore((s) => s.clearSession)
  const navigate = useNavigate()
  useScrollToTop()

  return (
    <div className="min-h-svh bg-paper text-court-cream">
      <SkipToContent />
      <div className="sticky top-0 z-nav flex flex-col">
        <header
          className="flex items-center justify-between border-b border-white/10 bg-atmosphere px-4 py-3.5 shadow-sm"
          style={{ paddingTop: 'max(0.875rem, env(safe-area-inset-top))' }}
        >
          <div>
            <div className="flex items-end">
              <BrandMark size={32} />
              <BrandWordmark size={23} className="-ml-2.5" />
            </div>
            <p className="mt-0.5 text-[11px] text-cream-200/50">{user?.name}</p>
          </div>
          <div className="flex items-center gap-2">
            <HighContrastToggle />
            <button
              onClick={() => {
                clearSession()
                navigate('/login', { replace: true })
              }}
              className="flex size-9 items-center justify-center rounded-full bg-white/10 text-cream-100 active:scale-95"
              aria-label="Log out"
            >
              <LogOut className="size-4" />
            </button>
          </div>
        </header>
        <OfflineBanner className="border-t-0 border-b" />
      </div>
      {user?.role === 'ORGANISER' && (
        <div className="border-b border-ember-200 bg-ember-100 px-4 py-2 text-center text-xs font-semibold text-ember-600">
          Operating as organiser.
        </div>
      )}
      <main id="main-content" className="mx-auto max-w-3xl px-4 py-5 pb-10 sm:px-6">
        <Outlet />
      </main>
    </div>
  )
}
