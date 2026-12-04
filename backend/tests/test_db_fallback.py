"""When the configured database cannot be reached at start-up (a free Render database that has expired, say), the
server runs on a temporary SQLite copy instead of failing its health check, and says so in /api/config and /healthz."""
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select

from app import core
from app.core import Base, User, ensure_database, settings
from app.main import app


def test_unreachable_database_falls_back_to_a_temporary_copy(monkeypatch):
    old_engine, old_url, old_flag = core.engine, settings.database_url, settings.db_temporary
    (Path(tempfile.gettempdir()) / "campusforge-temporary.db").unlink(missing_ok=True)
    dead = create_engine("postgresql+psycopg://nobody:nothing@127.0.0.1:1/none", connect_args={"connect_timeout": 2})
    monkeypatch.setattr(core, "engine", dead)
    monkeypatch.setattr(settings, "database_url", "postgresql+psycopg://nobody:nothing@127.0.0.1:1/none")
    try:
        eng = ensure_database(tries=2, wait=0)
        assert eng is not dead and str(eng.url).startswith("sqlite:///")
        assert settings.db_temporary is True
        Base.metadata.create_all(eng)
        with core.SessionLocal() as db:             # sessions now open on the temporary copy
            db.add(User(email="fallback@example.com", name="F", password_hash="x", role="student", status="active"))
            db.commit()
            assert db.scalar(select(User).where(User.email == "fallback@example.com")) is not None
    finally:
        core.SessionLocal.configure(bind=old_engine)
        core.engine = old_engine
        settings.database_url, settings.db_temporary = old_url, old_flag


def test_reachable_database_is_kept():
    eng = ensure_database(tries=1, wait=0)
    assert eng is core.engine and settings.db_temporary is False


def test_config_and_health_report_the_database():
    with TestClient(app) as client:
        assert client.get("/api/config").json()["db"] == "ok"
        h = client.get("/healthz").json()
        assert h["ok"] is True and h["database"] == "ok"


def test_supervisor_addresses_open_the_client():
    with TestClient(app) as client:
        for path in ("/supervisor", "/supervisors"):
            r = client.get(path)
            assert r.status_code in (200, 404) and (r.status_code == 404) == (client.get("/").status_code == 404)


def test_version_names_the_page_being_served():
    with TestClient(app) as client:
        v = client.get("/api/version").json()
        page = client.get("/")
        if page.status_code == 200:
            assert v["client"] == page.headers["etag"]
        else:
            assert v["client"] is None
