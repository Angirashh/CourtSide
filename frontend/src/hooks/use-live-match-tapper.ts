import { useCallback, useEffect, useRef, useState } from 'react'
import { liveMatchesApi, type ScoreUpdatePayload } from '@/lib/api/live-matches'
import { clearPending, getPending, putPending } from '@/lib/live-outbox'
import type { LiveMatchState } from '@/types/api'

// Phase 2.2.3: the real point-tapping interaction (architecture.md S:6.3). This is this
// codebase's first optimistic update and its first consumer of the 2.2.0 outbox module --
// every tap updates local state instantly, writes the latest payload to the outbox, then
// attempts the network call. A tap is never rolled back on failure/offline: the point was
// genuinely taken, and `useOutboxFlush` (mounted by the page, Phase 2.2.1) resends whatever
// is left queued on reconnect/visibility. The only thing that overrides a tap locally is the
// server telling us our `seq` is stale -- then we adopt its state immediately, since at that
// point our guess is provably wrong (someone/something else moved the match forward).

interface TapperState {
  game_no: number
  s1: number
  s2: number
  seq: number
}

function toTapperState(m: LiveMatchState): TapperState {
  return { game_no: m.game_no, s1: m.s1, s2: m.s2, seq: m.seq }
}

export function useLiveMatchTapper(
  matchId: string | undefined,
  match: LiveMatchState | undefined,
  options?: { cap?: number }
) {
  const [local, setLocal] = useState<TapperState | null>(match ? toTapperState(match) : null)
  const localRef = useRef(local)
  const sendingRef = useRef(false)
  const lastSentSeqRef = useRef(0)
  const cap = options?.cap

  const setBoth = useCallback((next: TapperState) => {
    localRef.current = next
    setLocal(next)
  }, [])

  // Adopt the server's state whenever it's at or ahead of ours -- first load, a poll that
  // picked up a change made elsewhere, or (rarely) this exact seq looping back around.
  // Never adopt a server state that's strictly behind ours: that's just a poll response that
  // raced an in-flight tap, not new information.
  useEffect(() => {
    if (!match) return
    if (!localRef.current || match.seq >= localRef.current.seq) {
      setBoth(toTapperState(match))
    }
  }, [match, setBoth])

  // Resume from a crashed/reloaded session: if the outbox still holds a payload newer than
  // whatever the query returned, that's the real last-known state (the point was taken, it
  // just hadn't been confirmed yet) -- show it instead of momentarily reverting. The mount
  // flush in `useOutboxFlush` (the page mounts it alongside this hook) resends it right after.
  useEffect(() => {
    if (!matchId) return
    getPending(matchId).then((pending) => {
      if (pending && (!localRef.current || pending.seq > localRef.current.seq)) {
        setBoth({ game_no: pending.game_no, s1: pending.s1, s2: pending.s2, seq: pending.seq })
      }
    })
  }, [matchId, setBoth])

  // A plain `const trySend = useCallback(() => { ... trySend() })` makes the callback
  // reference itself while its own declaration is still initializing -- works in practice
  // (the inner reference isn't evaluated until long after the `const` is assigned) but the
  // linter can't tell that, so the recursive call goes through a ref instead.
  const trySendRef = useRef<() => void>(() => {})

  const trySend = useCallback(() => {
    if (!matchId || sendingRef.current) return
    const state = localRef.current
    if (!state || state.seq <= lastSentSeqRef.current) return
    const payload: ScoreUpdatePayload = { seq: state.seq, game_no: state.game_no, s1: state.s1, s2: state.s2 }
    lastSentSeqRef.current = state.seq
    sendingRef.current = true
    liveMatchesApi
      .updateScore(matchId, payload)
      .then((res) => {
        if (!res.accepted && res.state) {
          setBoth(toTapperState(res.state))
        }
        return clearPending(matchId)
      })
      .catch(() => {
        // Offline or a genuine server error -- leave it queued; `useOutboxFlush` resends it.
      })
      .finally(() => {
        sendingRef.current = false
        // A newer tap may have landed while this request was in flight (coalesced into the
        // outbox, never sent on its own) -- drain it now instead of waiting for the next tap.
        trySendRef.current()
      })
  }, [matchId, setBoth])

  useEffect(() => {
    trySendRef.current = trySend
  }, [trySend])

  const adjust = useCallback(
    (side: 1 | 2, delta: 1 | -1) => {
      if (!matchId) return
      const base = localRef.current
      if (!base) return
      const clamp = (v: number) => Math.max(0, cap !== undefined ? Math.min(cap, v) : v)
      const nextS1 = side === 1 ? clamp(base.s1 + delta) : base.s1
      const nextS2 = side === 2 ? clamp(base.s2 + delta) : base.s2
      if (nextS1 === base.s1 && nextS2 === base.s2) return
      const next: TapperState = {
        game_no: base.game_no,
        seq: base.seq + 1,
        s1: nextS1,
        s2: nextS2,
      }
      setBoth(next)
      void putPending(matchId, { seq: next.seq, game_no: next.game_no, s1: next.s1, s2: next.s2 }).then(trySend)
    },
    [cap, matchId, setBoth, trySend]
  )

  const tap = useCallback((side: 1 | 2) => adjust(side, 1), [adjust])

  return { state: local, tap, adjust }
}
