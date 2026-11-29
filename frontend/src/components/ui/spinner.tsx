import { Loader2 } from 'lucide-react'
import { cn } from '@/lib/utils'
import { FullPageBrandLoader } from '@/components/brand/brand-loader'

export function Spinner({ className }: { className?: string }) {
  return (
    <Loader2
      role="status"
      aria-label="Loading"
      className={cn('size-5 animate-spin text-ember-500', className)}
    />
  )
}

/** Re-exported from `brand-loader.tsx` so existing `FullPageSpinner` imports keep working --
 * the "no layout yet" full-page wait is now the looping brand mark, not the inline spinner. */
export const FullPageSpinner = FullPageBrandLoader
