import pytest

from app.live.state import LiveMatchState
from app.live.store import InMemoryLiveStore


@pytest.fixture
def store():
    return InMemoryLiveStore()


def _match(match_id="M_1", tournament_id="TOURN_1", **kwargs):
    return LiveMatchState(id=match_id, tournament_id=tournament_id, status="PENDING", **kwargs)


def test_upsert_then_get_match(store):
    store.upsert_match(_match())
    found = store.get_match("M_1")
    assert found is not None
    assert found.id == "M_1"


def test_get_match_missing_returns_none(store):
    assert store.get_match("does-not-exist") is None


def test_upsert_overwrites_existing_match_in_place(store):
    store.upsert_match(_match(s1=0, s2=0))
    store.upsert_match(_match(s1=5, s2=3))
    assert store.get_match("M_1").s1 == 5


def test_get_tournament_creates_nothing_until_upsert(store):
    assert store.get_tournament("TOURN_1") is None
    store.upsert_match(_match())
    tournament = store.get_tournament("TOURN_1")
    assert tournament is not None
    assert "M_1" in tournament.matches


def test_mark_dirty_and_drain_dirty(store):
    store.upsert_match(_match("M_1"))
    store.upsert_match(_match("M_2"))
    store.mark_dirty("TOURN_1", "M_1")

    drained = store.drain_dirty("TOURN_1")
    assert [m.id for m in drained] == ["M_1"]
    # Draining clears the dirty set -- a second drain with nothing newly marked is empty.
    assert store.drain_dirty("TOURN_1") == []


def test_drain_dirty_on_unknown_tournament_returns_empty(store):
    assert store.drain_dirty("no-such-tournament") == []


def test_mark_dirty_ignores_match_removed_before_drain(store):
    store.upsert_match(_match("M_1"))
    store.mark_dirty("TOURN_1", "M_1")
    store.mark_dirty("TOURN_1", "M_ghost")  # never upserted -- shouldn't crash or appear
    drained = store.drain_dirty("TOURN_1")
    assert [m.id for m in drained] == ["M_1"]


def test_list_dirty_tournaments_only_lists_tournaments_with_dirty_matches(store):
    store.upsert_match(_match("M_1", "TOURN_1"))
    store.upsert_match(_match("M_2", "TOURN_2"))
    store.mark_dirty("TOURN_2", "M_2")
    assert store.list_dirty_tournaments() == ["TOURN_2"]


def test_remove_tournament_clears_its_matches_and_index(store):
    store.upsert_match(_match("M_1", "TOURN_1"))
    store.remove_tournament("TOURN_1")
    assert store.get_tournament("TOURN_1") is None
    assert store.get_match("M_1") is None


def test_remove_tournament_does_not_affect_other_tournaments(store):
    store.upsert_match(_match("M_1", "TOURN_1"))
    store.upsert_match(_match("M_2", "TOURN_2"))
    store.remove_tournament("TOURN_1")
    assert store.get_match("M_2") is not None
