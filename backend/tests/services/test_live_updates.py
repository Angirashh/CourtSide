from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import models
from app.services.live_updates import notify_tournament_changed


def test_notify_tournament_changed_is_a_noop_on_sqlite():
    """Every mutating endpoint calls this unconditionally, and it must never raise when the
    bound session isn't Postgres -- LISTEN/NOTIFY is Postgres-only. Uses its own throwaway
    SQLite session rather than the shared db_session fixture, which runs on real Postgres (see
    conftest.py) and so can't exercise this no-op path itself."""
    engine = create_engine("sqlite://")
    models.Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()

    tournament = models.Tournament(name="T", format=models.TournamentFormat.ROUND_ROBIN)
    session.add(tournament)
    session.commit()

    notify_tournament_changed(session, tournament.id)  # must not raise
    session.close()
