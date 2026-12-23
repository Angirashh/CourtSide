import { useMemo, useRef, useState } from 'react'
import { Carousel, type CarouselHandle } from '@/components/ui/carousel'
import { cn, compareByScheduledTime } from '@/lib/utils'
import { FixtureMatchRow } from './fixture-match-row'
import { RoundStepper } from './round-stepper'
import type { Match, Player } from '@/types/api'

export function SwissLadder({
  matches,
  playersById,
  courtsById,
  nextUpIds,
}: {
  matches: Match[]
  playersById: Map<string, Player>
  courtsById: Map<string, string>
  nextUpIds: Set<string>
}) {
  const rounds = useMemo(() => Array.from(new Set(matches.map((m) => m.round_num))).sort((a, b) => a - b), [matches])
  const roundComplete = useMemo(
    () => rounds.map((round) => matches.filter((m) => m.round_num === round).every((m) => m.is_completed)),
    [rounds, matches]
  )

  // Land on the first round that still has something left to play, so players don't have to
  // swipe past every round they've already seen just to find where things stand right now.
  const defaultIndex = useMemo(() => {
    const idx = roundComplete.findIndex((complete) => !complete)
    return idx === -1 ? Math.max(rounds.length - 1, 0) : idx
  }, [roundComplete, rounds.length])

  const [activeIndex, setActiveIndex] = useState(defaultIndex)
  const carouselRef = useRef<CarouselHandle>(null)

  return (
    <div className="space-y-2.5">
      <RoundStepper
        id="swiss-rounds-stepper"
        ariaLabel="Swiss rounds"
        rounds={rounds}
        roundComplete={roundComplete}
        activeIndex={activeIndex}
        onSelect={(i) => {
          setActiveIndex(i)
          carouselRef.current?.goTo(i)
        }}
      />
      <Carousel
        ref={carouselRef}
        defaultIndex={defaultIndex}
        slideClassName="basis-full"
        hideDots
        onActiveChange={setActiveIndex}
        renderControls={(controls) => <div className="hidden justify-end sm:mb-2 sm:flex">{controls}</div>}
      >
        {rounds.map((round, roundIdx) => {
          const roundMatches = matches.filter((m) => m.round_num === round).sort(compareByScheduledTime)
          const priorCount = matches.filter((m) => m.round_num < round).length
          const matchNumberById = new Map(roundMatches.map((m, i) => [m.id, priorCount + i + 1]))
          return (
            <div
              key={round}
              className={cn(
                'grid gap-2 transition-opacity duration-300 sm:grid-cols-2 lg:grid-cols-3',
                roundIdx === activeIndex ? 'opacity-100' : 'opacity-45'
              )}
            >
              {[...roundMatches]
                .sort((a, b) => Number(a.is_completed) - Number(b.is_completed))
                .map((match) => (
                  <FixtureMatchRow
                    key={match.id}
                    match={match}
                    playersById={playersById}
                    courtName={match.court_id ? courtsById.get(match.court_id) : undefined}
                    index={matchNumberById.get(match.id)}
                    isNextUp={nextUpIds.has(match.id)}
                  />
                ))}
            </div>
          )
        })}
      </Carousel>
    </div>
  )
}
