import { Contrast } from 'lucide-react'
import { useHighContrast } from '@/hooks/use-high-contrast'
import { cn } from '@/lib/utils'

/** A 44px toggle for the outdoor/high-contrast mode (see use-high-contrast.ts) -- placed in every
    shell's header, not tucked into a settings page, since the moment someone needs it is a court
    or a stand in direct sun, not a menu they'd think to go looking in. */
export function HighContrastToggle({ className }: { className?: string }) {
  const [enabled, toggle] = useHighContrast()

  return (
    <button
      type="button"
      onClick={toggle}
      aria-pressed={enabled}
      aria-label={enabled ? 'Turn off high-contrast mode' : 'Turn on high-contrast mode for bright light'}
      className={cn(
        'flex size-11 shrink-0 items-center justify-center rounded-full transition-colors active:scale-95',
        enabled ? 'bg-ember-500 text-ink' : 'bg-white/10 text-court-cream/60 hover:text-court-cream/85',
        className
      )}
    >
      <Contrast className="size-4" aria-hidden="true" />
    </button>
  )
}
