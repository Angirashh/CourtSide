"""Phase 3.2: one-time backfill of Layer B read models for every already-completed
tournament. Not part of the app -- run manually once (per environment) after the Phase 3.0/3.1
migrations have landed.

Calls the same `rebuild_tournament_read_models` the `end_tournament` route calls today, in
tournament `starts_at` order, one commit per tournament (so a failure partway through doesn't
lose already-backfilled tournaments). Deliberately does NOT call `finalize_athlete_career_stats`/
`finalize_team_athlete_career_stats` -- those already ran once, at each tournament's original
`end_tournament` call, and are additive (`+=`); calling them again here would double-count.

After backfilling, prints a per-player comparison between the new `player_profile` aggregates
and the existing `Player.matches_played/matches_won/matches_lost/tournaments_played` columns --
mismatches are reported, not silently corrected, since a mismatch means something upstream needs
a closer look, not a blind overwrite.
"""
from app.db import models
from app.db.session import SessionLocal
from app.services.read_models import rebuild_tournament_read_models


def backfill() -> None:
    db = SessionLocal()
    try:
        tournaments = (
            db.query(models.Tournament)
            .filter(models.Tournament.status == models.TournamentStatus.COMPLETED)
            .order_by(models.Tournament.starts_at)
            .all()
        )
        print(f"Found {len(tournaments)} completed tournament(s) to backfill.")
        for t in tournaments:
            print(f"  Rebuilding read models for {t.id} ({t.name!r}, {t.starts_at})...")
            rebuild_tournament_read_models(t.id, db)
            db.commit()
        print("Backfill complete.\n")
        _compare_against_existing_stats(db)
    finally:
        db.close()


def _compare_against_existing_stats(db) -> None:
    print("Comparing player_profile aggregates against existing Player stat columns:")
    profiles = db.query(models.PlayerProfile).all()
    mismatches = 0
    for profile in profiles:
        player = db.query(models.Player).filter(models.Player.id == profile.player_id).first()
        if player is None:
            continue
        diffs = []
        if profile.matches_played != player.matches_played:
            diffs.append(f"matches_played: profile={profile.matches_played} player={player.matches_played}")
        if profile.wins != player.matches_won:
            diffs.append(f"wins: profile={profile.wins} player={player.matches_won}")
        if profile.losses != player.matches_lost:
            diffs.append(f"losses: profile={profile.losses} player={player.matches_lost}")
        if profile.tournaments_played != player.tournaments_played:
            diffs.append(f"tournaments_played: profile={profile.tournaments_played} player={player.tournaments_played}")
        if diffs:
            mismatches += 1
            print(f"  MISMATCH {player.id} ({player.name!r}): " + "; ".join(diffs))
    if mismatches == 0:
        print(f"  All {len(profiles)} player(s) match. No mismatches found.")
    else:
        print(f"  {mismatches} of {len(profiles)} player(s) mismatched -- see above.")


if __name__ == "__main__":
    backfill()
