"""Phase 2.1's in-memory live-match state. See docs/architecture.md S:6.4.

Pure data containers -- no DB, no async, no business logic. The accept/reject-by-`seq` rule,
durable-action transactions, and broadcast triggering all belong to later Phase 2.1 sub-steps
(`routes.py`/`broadcaster.py`); this module only describes what a live match's state looks
like in memory and how a tournament's matches are grouped for the flush loop to walk.
"""
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set


@dataclass
class LiveMatchState:
    """One match's current live-scoring state, held in memory while its tournament is in
    progress. `status`/`result_type` are plain strings (enum `.value`), not the enum classes
    themselves -- this state is serialized straight into SSE/recovery payloads and never needs
    enum-identity comparisons (see round_labels.py's docstring for why this codebase treats
    cross-Enum-class `==` as a known trap)."""
    id: str
    tournament_id: str
    status: str
    court_id: Optional[str] = None
    court_name: Optional[str] = None
    side1_name: str = "TBD"
    side2_name: str = "TBD"
    game_no: int = 1
    s1: int = 0
    s2: int = 0
    # Completed games so far, same shape as LiveMatch.games: [{"g","s1","s2","winner"}, ...]
    games: List[dict] = field(default_factory=list)
    # Highest accepted PUT /score payload's seq -- the operator API's accept/reject check
    # (payload.seq > seq) lives in routes.py (2.1.5), not here.
    seq: int = 0

    def to_delta_dict(self) -> dict:
        """The exact shape the viewer API's delta/snapshot messages carry
        (architecture.md S:6.5) -- excludes `seq`/`tournament_id`, internal/operator-only
        bookkeeping a viewer never needs."""
        return {
            "id": self.id,
            "status": self.status,
            "court": self.court_name,
            "game_no": self.game_no,
            "s1": self.s1,
            "s2": self.s2,
            "games": self.games,
            "side1": self.side1_name,
            "side2": self.side2_name,
        }

    def to_operator_dict(self) -> dict:
        """Shape for operator-facing responses (`GET`/`start`/`score`) -- the same fields a
        viewer gets via `to_delta_dict()` plus `seq`, which only an operator's client needs
        (to know what to send as its next `PUT /score` call's `seq`)."""
        return {**self.to_delta_dict(), "seq": self.seq}


@dataclass
class TournamentLiveState:
    """All of one tournament's live matches, plus what the 500ms flush loop
    (`broadcaster.py`, 2.1.2) needs: which matches changed since the last flush, and a
    monotonically increasing `version` viewers use to detect a missed delta."""
    tournament_id: str
    matches: Dict[str, LiveMatchState] = field(default_factory=dict)
    version: int = 0
    dirty: Set[str] = field(default_factory=set)
