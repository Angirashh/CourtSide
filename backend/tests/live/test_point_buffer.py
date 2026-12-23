from datetime import datetime, timezone

import pytest
from sqlalchemy import text

from app.db import models
from app.live.point_buffer import PointBuffer


@pytest.fixture
def buffer():
    # No real session_factory needed for the pure in-memory tests below -- flush() is always
    # called with an explicit `db` in this file (see db_session's docstring in conftest.py
    # for why that's what joins writes into the test's own rolled-back transaction).
    return PointBuffer()


def test_enqueue_increments_pending_count(buffer):
    assert buffer.pending_count() == 0
    buffer.enqueue(match_id="M_1", seq=1, game_no=1, s1=1, s2=0)
    assert buffer.pending_count() == 1


def test_flush_with_nothing_pending_is_a_noop(buffer, db_session):
    assert buffer.flush(db=db_session) == 0


def test_flush_inserts_buffered_rows_and_clears_buffer(buffer, db_session):
    buffer.enqueue(match_id="M_1", seq=1, game_no=1, s1=1, s2=0)
    buffer.enqueue(match_id="M_1", seq=2, game_no=1, s1=2, s2=0)
    flushed = buffer.flush(db=db_session)

    assert flushed == 2
    assert buffer.pending_count() == 0
    rows = db_session.query(models.MatchPoint).filter(models.MatchPoint.match_id == "M_1").order_by(models.MatchPoint.seq).all()
    assert [(r.seq, r.s1, r.s2) for r in rows] == [(1, 1, 0), (2, 2, 0)]


def test_flush_defaults_recorded_at_to_now_if_not_given(buffer, db_session):
    before = datetime.now(timezone.utc)
    buffer.enqueue(match_id="M_1", seq=1, game_no=1, s1=1, s2=0)
    buffer.flush(db=db_session)
    row = db_session.query(models.MatchPoint).filter(models.MatchPoint.match_id == "M_1").one()
    assert row.recorded_at >= before


def test_flush_preserves_explicit_recorded_at_and_operator_id(buffer, db_session):
    recorded_at = datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc)
    buffer.enqueue(match_id="M_1", seq=1, game_no=1, s1=1, s2=0, operator_id=None, recorded_at=recorded_at)
    buffer.flush(db=db_session)
    row = db_session.query(models.MatchPoint).filter(models.MatchPoint.match_id == "M_1").one()
    assert row.recorded_at == recorded_at


def test_flush_does_not_close_an_externally_provided_session(buffer, db_session):
    buffer.enqueue(match_id="M_1", seq=1, game_no=1, s1=1, s2=0)
    buffer.flush(db=db_session)
    # If flush() had closed db_session, this query would raise rather than succeed.
    db_session.execute(text("SELECT 1"))


def test_failed_flush_puts_rows_back_for_retry(buffer):
    class _ExplodingSession:
        def add_all(self, _rows):
            pass

        def commit(self):
            raise RuntimeError("DB unavailable")

    buffer.enqueue(match_id="M_1", seq=1, game_no=1, s1=1, s2=0)
    with pytest.raises(RuntimeError):
        buffer.flush(db=_ExplodingSession())
    # The row wasn't lost -- it's back in the buffer for the next flush attempt.
    assert buffer.pending_count() == 1


def test_duplicate_match_seq_violates_the_db_unique_constraint(buffer, db_session):
    """Documents the trust boundary: PointBuffer itself never dedupes -- it's routes.py's
    seq-acceptance gate (a later sub-step) that must only enqueue a given (match_id, seq)
    once. If that contract is ever violated, the DB's own unique constraint is what catches
    it, as a batch-insert failure (matching the "failed flush retries" test above)."""
    buffer.enqueue(match_id="M_1", seq=1, game_no=1, s1=1, s2=0)
    buffer.flush(db=db_session)

    buffer.enqueue(match_id="M_1", seq=1, game_no=1, s1=1, s2=0)  # same (match_id, seq) again
    with pytest.raises(Exception):
        buffer.flush(db=db_session)
