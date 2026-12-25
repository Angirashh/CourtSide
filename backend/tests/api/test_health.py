from app.api.dependencies import get_db
from app.main import app


def test_health_reports_healthy_when_db_reachable(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "healthy", "database": "ok"}


def test_health_reports_unhealthy_when_db_unreachable(client):
    # The `client` fixture already overrides get_db for the test's own session; here we
    # re-override it with a session that raises, to prove the route's except branch -- the
    # `client` fixture's own teardown clears overrides afterwards regardless.
    class _BrokenSession:
        def execute(self, *args, **kwargs):
            raise RuntimeError("connection refused")

    def _broken_get_db():
        yield _BrokenSession()

    app.dependency_overrides[get_db] = _broken_get_db

    response = client.get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "unhealthy", "database": "error"}
