import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.services.schedule_job.compute import _build_swiss_template_matches, default_swiss_rounds
from app.db import models
from app.services.fixture_engine.datatypes import Player as EnginePlayer
from app.services.fixture_engine.fixture_engine import FixtureEngine
from app.services.match_progression import finalize_match_result

TID = "T1"


def _persist_swiss_tournament(db, num_players: int, num_rounds: int):
    db.add(models.Tournament(id=TID, name="Swiss test", format=models.TournamentFormat.SWISS_KNOCKOUT))
    for i in range(1, num_players + 1):
        db.add(models.Entry(id=f"P{i}", tournament_id=TID, name=f"Player {i}", seed=i))
    db.flush()

    engine_players = [EnginePlayer(id=f"P{i}", name=f"Player {i}", seed=i) for i in range(1, num_players + 1)]
    template = _build_swiss_template_matches(engine_players, FixtureEngine(), num_swiss_rounds=num_rounds)

    # No placeholder Entry rows anymore (Phase 2.0.3.2) -- an unresolved TBD slot's descriptive
    # string goes straight into side*_source instead, unscoped (side*_source isn't a primary
    # key, so there's no cross-tournament collision to guard against the way the old
    # placeholder Entry.id scoping did).
    def resolve(pid):
        if pid and pid.startswith("TBD"):
            return None, pid
        return pid, None

    for m in template:
        side1_entry1_id, side1_source = resolve(m.player1_id)
        side2_entry1_id, side2_source = resolve(m.player2_id)
        is_decided_bye = m.is_bye and m.is_completed
        db.add(models.LiveMatch(
            id=f"{TID}_{m.id}", tournament_id=TID, stage=models.LiveMatchStage(m.stage.value),
            round_num=m.round_num,
            side1_entry1_id=side1_entry1_id, side2_entry1_id=side2_entry1_id,
            side1_source=side1_source, side2_source=side2_source,
            status=models.LiveMatchStatus.COMPLETED if m.is_completed else models.LiveMatchStatus.SCHEDULED,
            result_type=models.MatchResultType.BYE if is_decided_bye else None,
            winner_side=1 if is_decided_bye else None,
        ))
    db.commit()


def _round(db, n):
    return db.query(models.LiveMatch).filter(
        models.LiveMatch.tournament_id == TID, models.LiveMatch.stage == models.LiveMatchStage.SWISS, models.LiveMatch.round_num == n
    ).all()


def _play_round(db, n):
    for m in _round(db, n):
        if not m.is_completed:
            finalize_match_result(m, m.player1_id, db)
    db.commit()


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    models.Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def test_default_round_count():
    assert default_swiss_rounds(11) == 4
    assert default_swiss_rounds(8) == 3
    assert default_swiss_rounds(2) == 1


def test_later_rounds_never_repeat_earlier_pairings_or_byes(db):
    _persist_swiss_tournament(db, num_players=7, num_rounds=4)

    seen_pairs, byes = set(), []
    for rnd in range(1, 5):
        matches = _round(db, rnd)
        assert all(not m.player1_id.startswith(("T1_TBD", "TBD")) for m in matches), f"round {rnd} not resolved"
        playable = [m for m in matches if not m.is_bye]
        bye = [m for m in matches if m.is_bye]
        assert len(playable) == 3 and len(bye) == 1
        for m in playable:
            pair = frozenset({m.player1_id, m.player2_id})
            assert pair not in seen_pairs, f"round {rnd} repeats {sorted(pair)}"
            seen_pairs.add(pair)
        byes.append(bye[0].player1_id)
        assert bye[0].is_completed and bye[0].winner_id == bye[0].player1_id
        _play_round(db, rnd)

    assert len(set(byes)) == len(byes), "a player received a second bye"


def test_next_round_pairs_winners_together(db):
    _persist_swiss_tournament(db, num_players=8, num_rounds=3)
    r1 = _round(db, 1)
    winners = {m.player1_id for m in r1}
    _play_round(db, 1)

    for m in _round(db, 2):
        assert (m.player1_id in winners) == (m.player2_id in winners), "a winner was paired against a loser"


def test_bye_slot_is_not_a_court_slot_and_even_field_has_none(db):
    _persist_swiss_tournament(db, num_players=8, num_rounds=3)
    assert not any(m.is_bye for m in _round(db, 2))
    assert len(_round(db, 2)) == 4
