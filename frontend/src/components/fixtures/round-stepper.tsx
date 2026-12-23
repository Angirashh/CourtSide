import { Fragment } from 'react'
import { LayoutGroup, motion } from 'framer-motion'
import { Check } from 'lucide-react'
import { usePrefersReducedMotion } from '@/hooks/use-reduced-motion'
import { cn } from '@/lib/utils'

/**
 * Animated horizontal round stepper joined by a progress trail.
 * Active round expands into a "Round N" ember pill so completed and active rounds stay visually distinct.
 */
export function RoundStepper({
  id,
  ariaLabel,
  rounds,
  roundComplete,
  activeIndex,
  onSelect,
}: {
  id: string
  ariaLabel: string
  rounds: number[]
  roundComplete: boolean[]
  activeIndex: number
  onSelect: (index: number) => void
}) {
  const reducedMotion = usePrefersReducedMotion()
  const pillTransition = reducedMotion
    ? { duration: 0 }
    : { type: 'spring' as const, stiffness: 420, damping: 32 }

  return (
    <LayoutGroup id={id}>
      <div className="flex w-full min-w-0 items-center overflow-x-auto no-scrollbar" role="tablist" aria-label={ariaLabel}>
        {rounds.map((round, i) => {
          const isActive = i === activeIndex
          const isDone = roundComplete[i]
          return (
            <Fragment key={round}>
              <motion.button
                layout={!reducedMotion}
                transition={pillTransition}
                type="button"
                role="tab"
                aria-selected={isActive}
                aria-label={`Round ${round}${isDone ? ', completed' : ''}`}
                onClick={() => onSelect(i)}
                className="group relative inline-flex min-h-11 min-w-11 shrink-0 items-center justify-center rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ember-500"
              >
                {isActive ? (
                  <motion.span
                    layoutId={`${id}-active-pill`}
                    transition={pillTransition}
                    className="inline-flex h-8 items-center gap-1.5 whitespace-nowrap rounded-full bg-ember-500 px-3 font-sans text-xs font-bold text-ink shadow-[0_0_0_3px_rgba(255,101,56,0.22)] transition-transform group-active:scale-95"
                  >
                    <span>Round {round}</span>
                    {isDone && <Check className="size-3.5" strokeWidth={2.5} aria-hidden="true" />}
                  </motion.span>
                ) : (
                  <span
                    className={cn(
                      'inline-flex size-7 items-center justify-center rounded-full border text-xs font-bold tabular-nums transition-colors group-active:scale-95',
                      isDone
                        ? 'border-ember-500/45 bg-ember-500/15 text-ember-400 group-hover:border-ember-400 group-hover:bg-ember-500/25'
                        : 'border-white/15 bg-ink-card text-court-cream/60 group-hover:border-white/30 group-hover:text-court-cream'
                    )}
                  >
                    {round}
                  </span>
                )}
              </motion.button>
              {i < rounds.length - 1 && (
                <motion.div
                  layout={!reducedMotion}
                  transition={pillTransition}
                  aria-hidden="true"
                  className={cn(
                    'h-0.5 min-w-3 flex-1 rounded-full transition-colors duration-300',
                    isDone ? 'bg-ember-500/45' : 'bg-white/12'
                  )}
                />
              )}
            </Fragment>
          )
        })}
      </div>
    </LayoutGroup>
  )
}
