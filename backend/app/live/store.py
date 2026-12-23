"""Phase 2.1's live-state storage. See docs/architecture.md S:6.4/S:6.1.

`LiveStore` is a Protocol so this in-memory implementation can be swapped for a Redis-backed
one later ("hide it behind interfaces so it can move to Redis when a second server is added")
without touching any caller. Every method is synchronous even though callers run inside async
route handlers / the flush loop -- plain dict/set mutation never yields control mid-operation,
so there's no race window to guard with a lock, the same reasoning
`app/services/live_listener.py`'s `_subscribers` dict already relies on.
"""
from typing import Dict, List, Optional, Protocol

from app.live.state import LiveMatchState, TournamentLiveState


class LiveStore(Protocol):
    def get_match(self, match_id: str) -> Optional[LiveMatchState]: ...

    def upsert_match(self, state: LiveMatchState) -> None: ...

    def get_tournament(self, tournament_id: str) -> Optional[TournamentLiveState]: ...

    def mark_dirty(self, tournament_id: str, match_id: str) -> None: ...

    def drain_dirty(self, tournament_id: str) -> List[LiveMatchState]:
        """Returns the tournament's dirty matches and clears its dirty set -- called once per
        flush tick, per dirty tournament."""
        ...

    def list_dirty_tournaments(self) -> List[str]: ...

    def remove_tournament(self, tournament_id: str) -> None: ...


class InMemoryLiveStore:
    """The only implementation today. See `LiveStore`'s docstring for why no lock is needed."""

    def __init__(self) -> None:
        self._tournaments: Dict[str, TournamentLiveState] = {}
        # match_id -> tournament_id, so get_match doesn't need to scan every tournament.
        self._match_tournament: Dict[str, str] = {}

    def _ensure_tournament(self, tournament_id: str) -> TournamentLiveState:
        if tournament_id not in self._tournaments:
            self._tournaments[tournament_id] = TournamentLiveState(tournament_id=tournament_id)
        return self._tournaments[tournament_id]

    def get_match(self, match_id: str) -> Optional[LiveMatchState]:
        tournament_id = self._match_tournament.get(match_id)
        if tournament_id is None:
            return None
        tournament = self._tournaments.get(tournament_id)
        return tournament.matches.get(match_id) if tournament else None

    def upsert_match(self, state: LiveMatchState) -> None:
        tournament = self._ensure_tournament(state.tournament_id)
        tournament.matches[state.id] = state
        self._match_tournament[state.id] = state.tournament_id

    def get_tournament(self, tournament_id: str) -> Optional[TournamentLiveState]:
        return self._tournaments.get(tournament_id)

    def mark_dirty(self, tournament_id: str, match_id: str) -> None:
        self._ensure_tournament(tournament_id).dirty.add(match_id)

    def drain_dirty(self, tournament_id: str) -> List[LiveMatchState]:
        tournament = self._tournaments.get(tournament_id)
        if not tournament or not tournament.dirty:
            return []
        matches = [tournament.matches[match_id] for match_id in tournament.dirty if match_id in tournament.matches]
        tournament.dirty.clear()
        return matches

    def list_dirty_tournaments(self) -> List[str]:
        return [tournament_id for tournament_id, state in self._tournaments.items() if state.dirty]

    def remove_tournament(self, tournament_id: str) -> None:
        tournament = self._tournaments.pop(tournament_id, None)
        if tournament:
            for match_id in tournament.matches:
                self._match_tournament.pop(match_id, None)
