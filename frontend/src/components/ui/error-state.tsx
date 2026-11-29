import type { LucideIcon } from 'lucide-react'
import { TriangleAlert } from 'lucide-react'
import { Button } from './button'
import { cn } from '@/lib/utils'

interface ErrorStateProps {
  icon?: LucideIcon
  title?: string
  description?: string
  onRetry?: () => void
  retryLabel?: string
  className?: string
}

// Mirrors EmptyState's layout exactly (same icon chip, spacing, dashed card) so a failed
// load and a genuinely empty result read as the same family of state, not two different UI
// languages -- only the icon tint (danger) and the retry action distinguish them.
export function ErrorState({
  icon: Icon = TriangleAlert,
  title = "Couldn't load this",
  description = 'Check your connection and try again.',
  onRetry,
  retryLabel = 'Try again',
  className,
}: ErrorStateProps) {
  return (
    <div
      role="alert"
      className={cn(
        'flex flex-col items-center justify-center gap-3 rounded-2xl border border-dashed border-white/15 bg-white/[0.03] px-6 py-14 text-center',
        className
      )}
    >
      <div className="flex size-12 items-center justify-center rounded-full bg-white/10 text-danger">
        <Icon className="size-6" aria-hidden="true" />
      </div>
      <div className="space-y-1">
        <p className="font-display text-base text-court-cream">{title}</p>
        {description && <p className="max-w-sm text-sm text-court-cream/60">{description}</p>}
      </div>
      {onRetry && (
        <Button variant="outline" size="sm" className="h-11" onClick={onRetry}>
          {retryLabel}
        </Button>
      )}
    </div>
  )
}
