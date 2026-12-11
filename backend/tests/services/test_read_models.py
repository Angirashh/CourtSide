import uuid
from datetime import datetime, timezone

from app.db import models
from app.services.read_models import rebuild_tournament_read_models
from app.services.team_competition import finalize_team_athlete_career_stats


def _tournament(db_session, format=models.TournamentFormat.KNOCKOUT, tournament_type=models.TournamentType.INDIVIDUAL):
    tournament = models.Tournament(name="Read Models Test", format=format, tournament_type=tournament_type)
    db_session.add(tournament)
    db_session.flush()
    return tournament


def _athlete_entry(db_session, tournament_id, name, seed=None):
    athlete = models.Player(name=name)
    db_session.add(athlete)
    db_session.flush()
    entry = models.Entry(
        id=f"P_{uuid.uuid4().hex[:8]}", tournament_id=tournament_id, athlete_id=athlete.id, name=name, seed=seed,
    )
    db_session.add(entry)
    db_session.flush()
    return athlete, entry


def _completed_match(db_session, tournament_id, stage, round_num, p1, p2, games, group_id=None):
    """`games`: list of (s1, s2) tuples, already from p1's perspective."""
    winner_side = 1 if sum(1 for s1, s2 in games if s1 > s2) > len(games) / 2 else 2
    match = models.LiveMatch(
        id=f"M_{uuid.uuid4().hex[:8]}", tournament_id=tournament_id, stage=stage, round_num=round_num,
        group_id=group_id, side1_entry1_id=p1.id, side2_entry1_id=p2.id,
        status=models.LiveMatchStatus.COMPLETED, result_type=models.MatchResultType.NORMAL,
        winner_side=winner_side,
        games=[{"g": i + 1, "s1": s1, "s2": s2, "winner": 1 if s1 > s2 else 2} for i, (s1, s2) in enumerate(games)],
        actual_end=datetime.now(timezone.utc),
    )
    db_session.add(match)
    db_session.flush()
    return match


# =====================================================================
# Individual KNOCKOUT: champion/runner-up/semi-finalist/group-stage placements
# =====================================================================
def test_knockout_placements_and_match_history(db_session):
    t = _tournament(db_session, format=models.TournamentFormat.KNOCKOUT)
    a1, p1 = _athlete_entry(db_session, t.id, "Asha", seed=1)
    a2, p2 = _athlete_entry(db_session, t.id, "Dev", seed=2)
    a3, p3 = _athlete_entry(db_session, t.id, "Rhea", seed=3)
    a4, p4 = _athlete_entry(db_session, t.id, "Kabir", seed=4)

    # Semis: p1 beats p2, p3 beats p4. Final: p1 beats p3.
    _completed_match(db_session, t.id, models.LiveMatchStage.KNOCKOUT, 1, p1, p2, [(21, 15), (21, 18)])
    _completed_match(db_session, t.id, models.LiveMatchStage.KNOCKOUT, 1, p3, p4, [(21, 10), (21, 12)])
    _completed_match(db_session, t.id, models.LiveMatchStage.KNOCKOUT, 2, p1, p3, [(21, 19), (18, 21), (21, 16)])
    db_session.commit()

    rebuild_tournament_read_models(t.id, db_session)
    db_session.commit()

    results = {
        r.player_id: r
        for r in db_session.query(models.PlayerTournamentResult).filter(models.PlayerTournamentResult.tournament_id == t.id).all()
    }
    assert results[a1.id].final_placement == 1
    assert results[a1.id].placement_label == "Champion"
    assert results[a3.id].final_placement == 2
    assert results[a3.id].placement_label == "Runner-up"
    assert results[a2.id].placement_label == "Semi-finalist"
    assert results[a2.id].final_placement is None
    assert results[a4.id].placement_label == "Semi-finalist"

    assert results[a1.id].matches_played == 2
    assert results[a1.id].wins == 2
    assert results[a1.id].losses == 0
    assert results[a1.id].games_won == 4  # 2 straight-game semis + a 3-game final won 2-1
    assert results[a1.id].games_lost == 1

    history = db_session.query(models.PlayerMatchHistory).filter(models.PlayerMatchHistory.player_id == a1.id).all()
    assert len(history) == 2
    assert all(h.result == "W" for h in history)
    assert all(h.result_type == "NORMAL" for h in history)

    profile = db_session.query(models.PlayerProfile).filter(models.PlayerProfile.player_id == a1.id).first()
    assert profile is not None
    assert profile.tournaments_played == 1
    assert profile.matches_played == 2
    assert profile.wins == 2
    assert profile.titles == 1
    assert profile.podiums == 1
    assert profile.best_placement == 1
    assert profile.recent_form == "WW"
    assert profile.current_streak == 2

    summary = db_session.query(models.TournamentSummary).filter(models.TournamentSummary.tournament_id == t.id).first()
    assert summary is not None
    assert summary.matches_played == 3


def test_rebuild_is_idempotent(db_session):
    t = _tournament(db_session, format=models.TournamentFormat.KNOCKOUT)
    a1, p1 = _athlete_entry(db_session, t.id, "Asha")
    a2, p2 = _athlete_entry(db_session, t.id, "Dev")
    _completed_match(db_session, t.id, models.LiveMatchStage.KNOCKOUT, 1, p1, p2, [(21, 15), (21, 18)])
    db_session.commit()

    rebuild_tournament_read_models(t.id, db_session)
    db_session.commit()
    rebuild_tournament_read_models(t.id, db_session)
    db_session.commit()

    history_count = db_session.query(models.PlayerMatchHistory).filter(models.PlayerMatchHistory.tournament_id == t.id).count()
    results_count = db_session.query(models.PlayerTournamentResult).filter(models.PlayerTournamentResult.tournament_id == t.id).count()
    summary_count = db_session.query(models.TournamentSummary).filter(models.TournamentSummary.tournament_id == t.id).count()
    assert history_count == 2  # one row per player, not duplicated
    assert results_count == 2
    assert summary_count == 1

    profile = db_session.query(models.PlayerProfile).filter(models.PlayerProfile.player_id == a1.id).first()
    assert profile.matches_played == 1  # not doubled by the second rebuild


# =====================================================================
# Individual ROUND_ROBIN: full rank from StandingsEngine
# =====================================================================
def test_round_robin_placements_use_full_rank(db_session):
    t = _tournament(db_session, format=models.TournamentFormat.ROUND_ROBIN)
    a1, p1 = _athlete_entry(db_session, t.id, "Asha", seed=1)
    a2, p2 = _athlete_entry(db_session, t.id, "Dev", seed=2)
    a3, p3 = _athlete_entry(db_session, t.id, "Rhea", seed=3)

    # Asha beats both; Dev beats Rhea; Rhea loses both -- clean 1/2/3 ranking.
    _completed_match(db_session, t.id, models.LiveMatchStage.ROUND_ROBIN, 1, p1, p2, [(21, 15), (21, 10)])
    _completed_match(db_session, t.id, models.LiveMatchStage.ROUND_ROBIN, 1, p1, p3, [(21, 10), (21, 12)])
    _completed_match(db_session, t.id, models.LiveMatchStage.ROUND_ROBIN, 1, p2, p3, [(21, 15), (21, 17)])
    db_session.commit()

    rebuild_tournament_read_models(t.id, db_session)
    db_session.commit()

    results = {
        r.player_id: r
        for r in db_session.query(models.PlayerTournamentResult).filter(models.PlayerTournamentResult.tournament_id == t.id).all()
    }
    assert results[a1.id].final_placement == 1
    assert results[a1.id].placement_label == "Champion"
    assert results[a2.id].final_placement == 2
    assert results[a2.id].placement_label == "Runner-up"
    assert results[a3.id].final_placement == 3
    assert results[a3.id].placement_label is None


# =====================================================================
# NO_RESULT: row exists, excluded from stats
# =====================================================================
def test_no_result_match_excluded_from_stats_but_row_exists(db_session):
    t = _tournament(db_session, format=models.TournamentFormat.ROUND_ROBIN)
    a1, p1 = _athlete_entry(db_session, t.id, "Asha")
    a2, p2 = _athlete_entry(db_session, t.id, "Dev")
    match = models.LiveMatch(
        id=f"M_{uuid.uuid4().hex[:8]}", tournament_id=t.id, stage=models.LiveMatchStage.ROUND_ROBIN,
        round_num=1, side1_entry1_id=p1.id, side2_entry1_id=p2.id,
        status=models.LiveMatchStatus.COMPLETED, result_type=models.MatchResultType.NO_RESULT,
        scheduled_start=datetime.now(timezone.utc),
    )
    db_session.add(match)
    db_session.commit()

    rebuild_tournament_read_models(t.id, db_session)
    db_session.commit()

    history = db_session.query(models.PlayerMatchHistory).filter(models.PlayerMatchHistory.player_id == a1.id).all()
    assert len(history) == 1
    assert history[0].result == "NR"
    assert history[0].result_type == "NO_RESULT"

    result = db_session.query(models.PlayerTournamentResult).filter(
        models.PlayerTournamentResult.player_id == a1.id, models.PlayerTournamentResult.tournament_id == t.id,
    ).first()
    assert result.matches_played == 0
    assert result.wins == 0
    assert result.losses == 0


# =====================================================================
# TEAM tournament: finalize_team_athlete_career_stats + rebuild_tournament_read_models
# =====================================================================
def test_team_tournament_career_stats_and_placements(db_session):
    t = _tournament(db_session, format=models.TournamentFormat.KNOCKOUT, tournament_type=models.TournamentType.TEAM)
    team1 = models.TournamentTeam(tournament_id=t.id, name="Team A")
    team2 = models.TournamentTeam(tournament_id=t.id, name="Team B")
    db_session.add_all([team1, team2])
    db_session.flush()

    a1, p1 = _athlete_entry(db_session, t.id, "Asha")
    a2, p2 = _athlete_entry(db_session, t.id, "Dev")
    p1.team_id = team1.id
    p2.team_id = team2.id
    db_session.flush()

    tie = models.TeamTie(
        tournament_id=t.id, stage=models.MatchStage.KNOCKOUT, round_num=1,
        team1_id=team1.id, team2_id=team2.id, winner_team_id=team1.id, is_completed=True,
    )
    db_session.add(tie)
    db_session.flush()
    game = models.LiveMatch(
        id=f"M_{uuid.uuid4().hex[:8]}", tournament_id=t.id, tie_id=tie.id, order_in_tie=1,
        stage=models.LiveMatchStage.FRIENDLY, round_num=1, side1_entry1_id=p1.id, side2_entry1_id=p2.id,
        status=models.LiveMatchStatus.COMPLETED, result_type=models.MatchResultType.NORMAL, winner_side=1,
        games=[{"g": 1, "s1": 21, "s2": 15, "winner": 1}, {"g": 2, "s1": 21, "s2": 18, "winner": 1}],
        actual_end=datetime.now(timezone.utc),
    )
    db_session.add(game)
    db_session.commit()

    finalize_team_athlete_career_stats(t.id, db_session)
    rebuild_tournament_read_models(t.id, db_session)
    db_session.commit()

    db_session.refresh(a1)
    db_session.refresh(a2)
    assert a1.matches_played == 1
    assert a1.matches_won == 1
    assert a1.tournaments_played == 1
    assert a2.matches_played == 1
    assert a2.matches_lost == 1

    result1 = db_session.query(models.PlayerTournamentResult).filter(models.PlayerTournamentResult.player_id == a1.id).first()
    assert result1.final_placement == 1
    assert result1.placement_label == "Champion"
    assert result1.wins == 1

    result2 = db_session.query(models.PlayerTournamentResult).filter(models.PlayerTournamentResult.player_id == a2.id).first()
    assert result2.final_placement == 2
    assert result2.placement_label == "Runner-up"
    assert result2.losses == 1


# =====================================================================
# Phase 3.2 backfill target: a pre-cutover tournament whose matches never moved off
# `LegacyMatch` (every real completed tournament today is in this shape -- `current_
# individual_matches` prefers `LegacyMatch` whenever it's non-empty, see match_lookup.py).
# =====================================================================
def test_legacy_match_backfill_path(db_session):
    t = _tournament(db_session, format=models.TournamentFormat.KNOCKOUT)
    a1, p1 = _athlete_entry(db_session, t.id, "Asha", seed=1)
    a2, p2 = _athlete_entry(db_session, t.id, "Dev", seed=2)
    a3, p3 = _athlete_entry(db_session, t.id, "Rhea", seed=3)
    a4, p4 = _athlete_entry(db_session, t.id, "Kabir", seed=4)

    def legacy_match(round_num, p1, p2, games):
        winner_side = 1 if sum(1 for s1, s2 in games if s1 > s2) > len(games) / 2 else 2
        winner = p1 if winner_side == 1 else p2
        match = models.LegacyMatch(
            tournament_id=t.id, stage=models.MatchStage.KNOCKOUT, round_num=round_num,
            player1_id=p1.id, player2_id=p2.id, winner_id=winner.id,
            status=models.MatchStatus.COMPLETED, is_completed=True,
            scores=[{"p1": s1, "p2": s2} for s1, s2 in games],
            actual_end_time=datetime.now(timezone.utc),
        )
        db_session.add(match)
        db_session.flush()
        return match

    legacy_match(1, p1, p2, [(21, 15), (21, 18)])
    legacy_match(1, p3, p4, [(21, 10), (21, 12)])
    legacy_match(2, p1, p3, [(21, 19), (18, 21), (21, 16)])
    db_session.commit()

    rebuild_tournament_read_models(t.id, db_session)
    db_session.commit()

    results = {
        r.player_id: r
        for r in db_session.query(models.PlayerTournamentResult).filter(models.PlayerTournamentResult.tournament_id == t.id).all()
    }
    assert results[a1.id].final_placement == 1
    assert results[a1.id].placement_label == "Champion"
    assert results[a1.id].matches_played == 2
    assert results[a1.id].wins == 2
    assert results[a1.id].games_won == 4
    assert results[a1.id].games_lost == 1
    assert results[a2.id].placement_label == "Semi-finalist"
    assert results[a4.id].placement_label == "Semi-finalist"

    history = db_session.query(models.PlayerMatchHistory).filter(models.PlayerMatchHistory.player_id == a1.id).all()
    assert len(history) == 2
    assert all(h.result == "W" for h in history)
    assert history[0].score_summary is not None

    profile = db_session.query(models.PlayerProfile).filter(models.PlayerProfile.player_id == a1.id).first()
    assert profile is not None
    assert profile.matches_played == 2
    assert profile.titles == 1


# =====================================================================
# Phase 3.3.1: opponent_player_id/partner_player_id must actually be populated, not left NULL --
# the athlete-insights port (rivals grouping, profile links) depends on these.
# =====================================================================
def test_opponent_player_id_is_populated(db_session):
    t = _tournament(db_session, format=models.TournamentFormat.KNOCKOUT)
    a1, p1 = _athlete_entry(db_session, t.id, "Asha")
    a2, p2 = _athlete_entry(db_session, t.id, "Dev")
    _completed_match(db_session, t.id, models.LiveMatchStage.KNOCKOUT, 1, p1, p2, [(21, 15), (21, 18)])
    db_session.commit()

    rebuild_tournament_read_models(t.id, db_session)
    db_session.commit()

    h1 = db_session.query(models.PlayerMatchHistory).filter(models.PlayerMatchHistory.player_id == a1.id).first()
    h2 = db_session.query(models.PlayerMatchHistory).filter(models.PlayerMatchHistory.player_id == a2.id).first()
    assert h1.opponent_player_id == a2.id
    assert h2.opponent_player_id == a1.id
    assert h1.partner_player_id is None  # singles -- no partner


# =====================================================================
# A completed match with neither actual_end_time nor scheduled_start_time set (e.g. test
# fixtures, or any other path that marks a match completed without the normal start/score
# flow) must still produce a participation, not vanish silently -- player_match_history.
# played_at is NOT NULL, and a tournament's own starts_at is the fallback.
# =====================================================================
def test_match_with_no_timestamp_still_counts(db_session):
    t = _tournament(db_session, format=models.TournamentFormat.KNOCKOUT)
    a1, p1 = _athlete_entry(db_session, t.id, "Asha")
    a2, p2 = _athlete_entry(db_session, t.id, "Dev")
    match = models.LiveMatch(
        id=f"M_{uuid.uuid4().hex[:8]}", tournament_id=t.id, stage=models.LiveMatchStage.KNOCKOUT, round_num=1,
        side1_entry1_id=p1.id, side2_entry1_id=p2.id, status=models.LiveMatchStatus.COMPLETED,
        result_type=models.MatchResultType.NORMAL, winner_side=1,
        games=[{"g": 1, "s1": 21, "s2": 15, "winner": 1}, {"g": 2, "s1": 21, "s2": 18, "winner": 1}],
    )
    db_session.add(match)
    db_session.commit()

    rebuild_tournament_read_models(t.id, db_session)
    db_session.commit()

    result = db_session.query(models.PlayerTournamentResult).filter(
        models.PlayerTournamentResult.player_id == a1.id, models.PlayerTournamentResult.tournament_id == t.id,
    ).first()
    assert result is not None
    assert result.matches_played == 1
    assert result.wins == 1

    history = db_session.query(models.PlayerMatchHistory).filter(models.PlayerMatchHistory.player_id == a1.id).first()
    assert history is not None
    assert history.played_at is not None
