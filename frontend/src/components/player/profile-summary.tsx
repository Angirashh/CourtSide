import { Pencil, Sparkles } from 'lucide-react'
import { Button } from '@/components/ui/button'

/** Shown inside the player's own hero card when they haven't filled in any profile info yet
    (first login, or just never got around to it) -- the chips themselves now live in PlayerHero. */
export function ProfileInfoNudge({ onEdit }: { onEdit: () => void }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-dashed border-white/15 bg-white/[0.03] px-4 py-3">
      <p className="flex items-center gap-2 text-sm text-court-cream/70">
        <Sparkles className="size-4 shrink-0 text-ember-500" aria-hidden="true" />
        Tell opponents and organisers a bit about your game.
      </p>
      <Button size="sm" variant="outline" onClick={onEdit}>
        <Pencil className="size-3.5" aria-hidden="true" /> Add profile info
      </Button>
    </div>
  )
}
