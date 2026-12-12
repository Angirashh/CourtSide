from app.db import models
from app.services.match_lookup import current_individual_matches


def _tournament(db_session, format=models.TournamentFormat.KNOCKOUT):
    t = models.Tournament(name="Lookup Test", format=format, tournament_type=models.TournamentType.INDIVIDUAL)
    db_session.add(t)
    db_session.flush()
    return t


def _entries(db_session, tournament_id):
    p1 = models.Entry(tournament_id=tournament_id, name="Asha")
    p2 = models.Entry(tournament_id=tournament_id, name="Dev")
    db_session.add_all([p1, p2])
    db_session.flush()
    return p1, p2


def test_prefers_live_match_when_both_tables_have_rows(db_session):
    """2026-12-11 bug: a tournament whose schedule predates the live-scoring engine still has
    its original rows in LegacyMatch (never cleared), plus a one-time-backfilled mirror in
    LiveMatch. Once the live engine starts/scores a match, only LiveMatch reflects it --
    callers must see that, not the untouched LegacyMatch row stuck on its old status."""
    t = _tournament(db_session)
    p1, p2 = _entries(db_session, t.id)

    legacy = models.LegacyMatch(
        id="M_shared", tournament_id=t.id, stage=models.MatchStage.KNOCKOUT, round_num=1,
        player1_id=p1.id, player2_id=p2.id, status=models.MatchStatus.SCHEDULED,
    )
    db_session.add(legacy)
    live = models.LiveMatch(
        id="M_shared", tournament_id=t.id, stage=models.LiveMatchStage.KNOCKOUT, round_num=1,
        side1_entry1_id=p1.id, side2_entry1_id=p2.id, status=models.LiveMatchStatus.IN_PROGRESS,
    )
    db_session.add(live)
    db_session.commit()

    matches = current_individual_matches(t.id, db_session)
    assert len(matches) == 1
    assert matches[0].status == models.LiveMatchStatus.IN_PROGRESS


def test_falls_back_to_legacy_when_live_is_empty(db_session):
    """A completed tournament whose backfill routed its rows into the archive table
    (matches_v2), not live_matches, per the 2026-12-07 backfill split -- live_matches is
    genuinely empty for it, and that must still resolve to the real LegacyMatch data."""
    t = _tournament(db_session)
    p1, p2 = _entries(db_session, t.id)
    legacy = models.LegacyMatch(
        tournament_id=t.id, stage=models.MatchStage.KNOCKOUT, round_num=1,
        player1_id=p1.id, player2_id=p2.id, winner_id=p1.id,
        status=models.MatchStatus.COMPLETED, is_completed=True,
    )
    db_session.add(legacy)
    db_session.commit()

    matches = current_individual_matches(t.id, db_session)
    assert len(matches) == 1
    assert matches[0].is_completed is True


def test_prefers_archived_match_over_legacy_when_live_is_empty(db_session):
    """Phase 2.0.3.6.2/.3: once a tournament closes, archive_tournament_matches moves its rows
    from LiveMatch into Match and deletes the LiveMatch rows -- LiveMatch then goes empty for
    it, and the archive must be preferred over whatever's left in LegacyMatch (which could be
    stale rows from before the tournament was ever on the live engine at all)."""
    t = _tournament(db_session)
    p1, p2 = _entries(db_session, t.id)
    legacy = models.LegacyMatch(
        tournament_id=t.id, stage=models.MatchStage.KNOCKOUT, round_num=1,
        player1_id=p1.id, player2_id=p2.id, winner_id=p1.id,
        status=models.MatchStatus.COMPLETED, is_completed=True,
    )
    archived = models.Match(
        id="M_shared", tournament_id=t.id, stage=models.LiveMatchStage.KNOCKOUT, round_num=1,
        side1_entry1_id=p1.id, side2_entry1_id=p2.id, status=models.LiveMatchStatus.COMPLETED,
        winner_side=1,
    )
    db_session.add_all([legacy, archived])
    db_session.commit()

    matches = current_individual_matches(t.id, db_session)
    assert len(matches) == 1
    assert matches[0].id == "M_shared"
    assert matches[0].winner_id == p1.id
