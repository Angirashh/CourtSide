from datetime import datetime, timedelta

from app.db import models
from app.services.read_models import rebuild_tournament_read_models

API = "/api/v1"


def _setup(db_session):
    """One athlete across two completed tournaments, with a mix of straight-game wins,
    comebacks, deciding-game losses, a walkover and a bye (the last two must be ignored)."""
    me = models.Player(id="ATH_me", name="Me")
    rival_ath = models.Player(id="ATH_rival", name="Rival")
    db_session.add_all([me, rival_ath])
    t1 = models.Tournament(
        id="T1", name="Spring Open", format=models.TournamentFormat.KNOCKOUT,
        status=models.TournamentStatus.COMPLETED, category=models.TournamentCategory.CORPORATE,
        created_at=datetime(2026, 1, 1),
    )
    t2 = models.Tournament(
        id="T2", name="Summer Open", format=models.TournamentFormat.KNOCKOUT,
        status=models.TournamentStatus.COMPLETED, created_at=datetime(2026, 6, 1),
    )
    db_session.add_all([t1, t2])
    db_session.flush()

    p1 = models.Entry(id="P_me1", tournament_id="T1", name="Me", athlete_id="ATH_me", final_placement=1)
    p2 = models.Entry(id="P_me2", tournament_id="T2", name="Me", athlete_id="ATH_me", final_placement=3)
    r1 = models.Entry(id="P_r1", tournament_id="T1", name="Rival", athlete_id="ATH_rival")
    r2 = models.Entry(id="P_r2", tournament_id="T2", name="Rival", athlete_id="ATH_rival")
    x1 = models.Entry(id="P_x1", tournament_id="T1", name="Xavier")
    y2 = models.Entry(id="P_y2", tournament_id="T2", name="Yusuf")
    db_session.add_all([p1, p2, r1, r2, x1, y2])
    db_session.flush()

    base = datetime(2026, 1, 1, 10)

    def m(mid, t, stage, rnd, a, b, winner, scores, offset, **kw):
        return models.LegacyMatch(
            id=mid, tournament_id=t, stage=stage, round_num=rnd, player1_id=a, player2_id=b,
            winner_id=winner, scores=scores, is_completed=True,
            actual_end_time=base + timedelta(minutes=offset), **kw,
        )

    G, K = models.MatchStage.GROUP, models.MatchStage.KNOCKOUT
    db_session.add_all([
        # T1: straight-games win vs Xavier (me as p2 -> scores oriented from p1)
        m("M1", "T1", G, 1, "P_x1", "P_me1", "P_me1", [{"p1": 10, "p2": 21}, {"p1": 12, "p2": 21}], 0),
        # T1: comeback deciding-game win vs Rival in knockout
        m("M2", "T1", K, 1, "P_me1", "P_r1", "P_me1", [{"p1": 19, "p2": 21}, {"p1": 21, "p2": 15}, {"p1": 22, "p2": 20}], 10),
        # T2: bye -- ignored
        m("M3", "T2", K, 1, "P_me2", None, "P_me2", None, 0, is_bye=True),
        # T2: walkover -- ignored
        m("M4", "T2", G, 1, "P_me2", "P_y2", "P_me2", None, 5, is_walkover=True),
        # T2: deciding-game knockout loss to Rival
        m("M5", "T2", K, 2, "P_r2", "P_me2", "P_r2", [{"p1": 21, "p2": 18}, {"p1": 17, "p2": 21}, {"p1": 21, "p2": 19}], 20),
    ])
    db_session.commit()

    # Phase 3.3: insights now read from the Layer B tables (player_match_history/
    # player_tournament_results), which this test's direct-DB fixture has to populate itself
    # since it doesn't go through the real POST /tournaments/{id}/end route.
    rebuild_tournament_read_models("T1", db_session)
    rebuild_tournament_read_models("T2", db_session)
    db_session.commit()


def test_athlete_insights(client, db_session):
    _setup(db_session)
    resp = client.get(f"{API}/athletes/ATH_me")
    assert resp.status_code == 200, resp.text
    ins = resp.json()["insights"]

    assert ins["titles"] == 1
    assert ins["podiums"] == 2
    assert ins["best_finish"] == 1

    # Played: M1 W, M2 W, M5 L (oldest -> newest)
    assert [r["won"] for r in ins["recent_form"]] == [False, True, True]
    assert ins["current_streak_kind"] == "L" and ins["current_streak_length"] == 1
    assert ins["longest_win_streak"] == 2

    assert ins["recent_form"][2]["games"] == [[21, 10], [21, 12]]  # oriented to "me"
    assert ins["games_won"] == 2 + 2 + 1
    assert ins["games_lost"] == 0 + 1 + 2
    assert ins["points_won"] == 42 + 62 + 58
    assert ins["points_lost"] == 22 + 56 + 59
    assert ins["straight_game_wins"] == 1
    assert ins["comeback_wins"] == 1
    assert ins["deciding_games_played"] == 2 and ins["deciding_games_won"] == 1
    # close games (<=2 pts): 19-21, 22-20, 19-21 -> played 3, won 1
    assert ins["close_games_played"] == 3 and ins["close_games_won"] == 1
    assert ins["knockout_matches_played"] == 2 and ins["knockout_matches_won"] == 1
    assert ins["opponents_faced"] == 2  # walkover opponent doesn't count
    assert ins["biggest_win"]["match_id"] == "M1"

    assert ins["rivals"] == [
        {"opponent_name": "Rival", "opponent_athlete_id": "ATH_rival", "played": 2, "won": 1, "lost": 1}
    ]

    # Every category bucket carries its own insights block too.
    cats = {c["category"]: c["insights"] for c in resp.json()["stats_by_category"]}
    assert cats["CORPORATE"]["titles"] == 1
    assert [r["match_id"] for r in cats["CORPORATE"]["recent_form"]] == ["M2", "M1"]
    assert cats[None]["rivals"] == []  # only one meeting with Rival in the uncategorised bucket


def test_athlete_insights_empty_for_new_athlete(client, db_session):
    db_session.add(models.Player(id="ATH_new", name="New"))
    db_session.commit()
    ins = client.get(f"{API}/athletes/ATH_new").json()["insights"]
    assert ins["recent_form"] == [] and ins["current_streak_kind"] is None and ins["rivals"] == []
