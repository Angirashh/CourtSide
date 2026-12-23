from app.live.state import LiveMatchState, TournamentLiveState


def test_to_delta_dict_excludes_internal_bookkeeping():
    state = LiveMatchState(
        id="M_a1", tournament_id="TOURN_x", status="IN_PROGRESS",
        court_id="CRT_1", court_name="Court 1", side1_name="Asha", side2_name="Dev",
        game_no=2, s1=19, s2=17, games=[{"g": 1, "s1": 21, "s2": 18, "winner": 1}], seq=42,
    )
    delta = state.to_delta_dict()
    assert delta == {
        "id": "M_a1", "status": "IN_PROGRESS", "court": "Court 1", "game_no": 2,
        "s1": 19, "s2": 17, "games": [{"g": 1, "s1": 21, "s2": 18, "winner": 1}],
        "side1": "Asha", "side2": "Dev",
    }
    assert "seq" not in delta
    assert "tournament_id" not in delta


def test_live_match_state_defaults():
    state = LiveMatchState(id="M_a1", tournament_id="TOURN_x", status="PENDING")
    assert state.court_id is None
    assert state.side1_name == "TBD"
    assert state.side2_name == "TBD"
    assert state.game_no == 1
    assert state.s1 == 0 and state.s2 == 0
    assert state.games == []
    assert state.seq == 0


def test_tournament_live_state_defaults_are_independent_per_instance():
    a = TournamentLiveState(tournament_id="TOURN_a")
    b = TournamentLiveState(tournament_id="TOURN_b")
    a.matches["M_1"] = LiveMatchState(id="M_1", tournament_id="TOURN_a", status="PENDING")
    a.dirty.add("M_1")
    assert b.matches == {}
    assert b.dirty == set()
