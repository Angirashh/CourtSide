import asyncio

import pytest

from app.live.broadcaster import InMemoryBroadcaster


@pytest.fixture
def broadcaster():
    return InMemoryBroadcaster(max_queue_size=2)


def test_subscribe_then_publish_delivers_message(broadcaster):
    queue = broadcaster.subscribe("TOURN_1")
    broadcaster.publish("TOURN_1", {"type": "delta", "version": 1})
    assert queue.get_nowait() == {"type": "delta", "version": 1}


def test_publish_to_unknown_tournament_is_a_noop(broadcaster):
    # No subscribers at all for this tournament -- must not raise.
    broadcaster.publish("no-such-tournament", {"type": "delta", "version": 1})


def test_publish_reaches_every_subscriber(broadcaster):
    q1 = broadcaster.subscribe("TOURN_1")
    q2 = broadcaster.subscribe("TOURN_1")
    broadcaster.publish("TOURN_1", {"v": 1})
    assert q1.get_nowait() == {"v": 1}
    assert q2.get_nowait() == {"v": 1}


def test_publish_does_not_cross_tournaments(broadcaster):
    q1 = broadcaster.subscribe("TOURN_1")
    q2 = broadcaster.subscribe("TOURN_2")
    broadcaster.publish("TOURN_1", {"v": 1})
    assert q1.get_nowait() == {"v": 1}
    assert q2.empty()


def test_unsubscribe_stops_further_delivery(broadcaster):
    queue = broadcaster.subscribe("TOURN_1")
    broadcaster.unsubscribe("TOURN_1", queue)
    broadcaster.publish("TOURN_1", {"v": 1})
    assert queue.empty()


def test_unsubscribe_unknown_queue_is_a_noop(broadcaster):
    broadcaster.subscribe("TOURN_1")
    other_queue = asyncio.Queue()
    broadcaster.unsubscribe("TOURN_1", other_queue)  # never subscribed -- must not raise
    assert broadcaster.subscriber_count("TOURN_1") == 1


def test_full_queue_drops_that_subscriber_but_not_others(broadcaster):
    stuck = broadcaster.subscribe("TOURN_1")  # maxsize=2, never drained
    healthy = broadcaster.subscribe("TOURN_1")

    broadcaster.publish("TOURN_1", {"v": 1})
    broadcaster.publish("TOURN_1", {"v": 2})
    healthy.get_nowait()
    healthy.get_nowait()
    # Third publish overflows `stuck` (still holding 2 unread messages) -- it should be
    # dropped from the subscriber set, while `healthy` (drained each time) keeps receiving.
    broadcaster.publish("TOURN_1", {"v": 3})

    assert broadcaster.subscriber_count("TOURN_1") == 1
    assert healthy.get_nowait() == {"v": 3}
    assert stuck.qsize() == 2  # still has its original 2 messages, never got the 3rd


def test_subscriber_count_reflects_active_subscribers(broadcaster):
    assert broadcaster.subscriber_count("TOURN_1") == 0
    q1 = broadcaster.subscribe("TOURN_1")
    broadcaster.subscribe("TOURN_1")
    assert broadcaster.subscriber_count("TOURN_1") == 2
    broadcaster.unsubscribe("TOURN_1", q1)
    assert broadcaster.subscriber_count("TOURN_1") == 1
