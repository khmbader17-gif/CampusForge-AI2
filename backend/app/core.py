"""Settings, database models, password hashing, sessions and document access rules."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import JSON, Column, DateTime, Integer, String, Text, create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
log = logging.getLogger("campusforge")
ROOT_DIR = BACKEND_DIR.parent
SEED = json.loads((Path(__file__).parent / "seed_data.json").read_text("utf-8"))


def _env(name, default=""):
    return os.environ.get(name, default)


def _env_bool(name, default):
    v = os.environ.get(name)
    return default if v is None or v.strip() == "" else v.strip().lower() in ("1", "true", "yes", "on")


def _env_float(name, default):
    try:
        return float(os.environ.get(name) or default)
    except ValueError:
        return default


def _env_int(name, default):
    try:
        return int(os.environ.get(name) or default)
    except ValueError:
        return default


def _db_url(url: str) -> str:
    """Hosting services such as Render hand out postgres:// or postgresql:// addresses; the server uses psycopg 3."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


class Settings:
    """All configuration comes from environment variables (see .env.example)."""

    def __init__(self):
        self.database_url = _db_url(_env("DATABASE_URL", "sqlite:///" + str(BACKEND_DIR / "campusforge.db")))
        self.secret_key = _env("SECRET_KEY", "")
        self.admin_email = _env("ADMIN_EMAIL").strip().lower()
        self.admin_password = _env("ADMIN_PASSWORD")
        self.admin_name = _env("ADMIN_NAME", "Administrator")
        self.institution_name = _env("INSTITUTION_NAME", "")
        self.allowed_domains = [d.strip().lower().lstrip("@") for d in _env("ALLOWED_EMAIL_DOMAINS").split(",") if d.strip()]
        self.allow_signup = _env_bool("ALLOW_SIGNUP", True)
        self.auto_approve = _env_bool("AUTO_APPROVE_SIGNUPS", True)
        self.session_days = _env_int("SESSION_DAYS", 14)
        self.cookie_secure = _env_bool("COOKIE_SECURE", True)
        self.anthropic_api_key = _env("ANTHROPIC_API_KEY", "")
        self.model_default = _env("CLAUDE_MODEL", "claude-sonnet-5-5")
        self.db_temporary = False          # set at start-up when the database could not be reached (ensure_database)
        self.model_quick = _env("CLAUDE_MODEL_QUICK", "claude-haiku-5-5")
        self.model_complex = _env("CLAUDE_MODEL_COMPLEX", "claude-opus-5-5")
        self.web_search = _env_bool("CLAUDE_WEB_SEARCH", True)
        self.web_search_tool = _env("CLAUDE_WEB_SEARCH_TOOL", "web_search_20250305")
        self.web_search_max_uses = _env_int("CLAUDE_WEB_SEARCH_MAX_USES", 6)
        self.ai_daily_limit = _env_int("AI_DAILY_LIMIT", 40)          # AI requests per account in 24 hours (0: no limit)
        self.ai_daily_total = _env_int("AI_DAILY_TOTAL", 0)           # AI requests for the whole server in 24 hours (0: no limit)
        self.ai_heartbeat_seconds = max(0.2, _env_float("AI_HEARTBEAT_SECONDS", 15.0))   # a quiet answer gets a keep-alive marker this often
        self.frontend_dir = Path(_env("FRONTEND_DIR", str(ROOT_DIR / "frontend")))


settings = Settings()


def utcnow():
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


JSONType = JSON().with_variant(JSONB(), "postgresql")


def add_missing_columns(db_engine):
    """create_all makes new tables but never changes old ones: a database from an earlier version gains the
    columns added since (users.permissions, ai_requests.error)."""
    from sqlalchemy import inspect, text
    insp = inspect(db_engine)
    have = {c["name"] for c in insp.get_columns("users")}
    if "permissions" not in have:
        with db_engine.begin() as conn:
            conn.execute(text("ALTER TABLE users ADD COLUMN permissions " + ("JSONB" if db_engine.dialect.name == "postgresql" else "JSON")))
    if insp.has_table("ai_requests") and "error" not in {c["name"] for c in insp.get_columns("ai_requests")}:
        with db_engine.begin() as conn:
            conn.execute(text("ALTER TABLE ai_requests ADD COLUMN error VARCHAR(40)"))


class User(Base):
    __tablename__ = "users"
    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    email = Column(String(255), unique=True, nullable=False, index=True)
    name = Column(String(120), nullable=False, default="")
    password_hash = Column(String(255), nullable=False)
    role = Column(String(20), nullable=False, default="ideas")        # ideas | student | supervisor | admin
    status = Column(String(20), nullable=False, default="active")     # active | pending | suspended
    permissions = Column(JSONType, nullable=True)                     # supervisors only: what the administrator lets them use; null = the default set
    institution = Column(String(160), nullable=False, default="")
    country = Column(String(2), nullable=False, default="")
    created_at = Column(DateTime(timezone=True), default=utcnow)
    last_login = Column(DateTime(timezone=True), nullable=True)


class SessionToken(Base):
    __tablename__ = "sessions"
    token_hash = Column(String(64), primary_key=True)
    user_id = Column(String(36), nullable=False, index=True)
    created_ts = Column(Integer, nullable=False)
    expires_ts = Column(Integer, nullable=False, index=True)


class Document(Base):
    """JSON documents addressed by path, e.g. data/users/<id>/p_x, submissions/<id>, org/catalog."""
    __tablename__ = "documents"
    path = Column(String(512), primary_key=True)
    collection = Column(String(512), nullable=False, index=True)
    doc_id = Column(String(200), nullable=False)
    owner_id = Column(String(36), nullable=True, index=True)
    data = Column(JSONType, nullable=False)
    version = Column(Integer, nullable=False, default=1)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id = Column(Integer, primary_key=True, autoincrement=True)
    at_ts = Column(Integer, nullable=False, index=True)
    user_id = Column(String(36), nullable=True, index=True)
    action = Column(String(40), nullable=False)
    detail = Column(JSONType, nullable=True)


class Idea(Base):
    """A project idea a student wrote on the students' page, and the supervisor's review of it."""
    __tablename__ = "ideas"
    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    author_id = Column(String(36), nullable=False, index=True)
    title = Column(String(160), nullable=False)
    description = Column(Text, nullable=False)
    status = Column(String(20), nullable=False, default="new")       # new | review | accepted | changes | declined
    reply = Column(Text, nullable=False, default="")
    created_ts = Column(Integer, nullable=False, index=True)
    reviewed_ts = Column(Integer, nullable=True)
    reviewed_by = Column(String(36), nullable=True)


class AIRequest(Base):
    __tablename__ = "ai_requests"
    id = Column(Integer, primary_key=True, autoincrement=True)
    at_ts = Column(Integer, nullable=False, index=True)
    user_id = Column(String(36), nullable=False, index=True)
    purpose = Column(String(20), nullable=False)
    model = Column(String(80), nullable=False)
    input_tokens = Column(Integer, nullable=False, default=0)
    output_tokens = Column(Integer, nullable=False, default=0)
    web_searches = Column(Integer, nullable=False, default=0)
    ok = Column(Integer, nullable=False, default=0)
    error = Column(String(40), nullable=True)        # why a request failed (key_rejected, no_credit, ...), never the message


def _make_engine(url):
    if url.startswith("sqlite"):
        return create_engine(url, connect_args={"check_same_thread": False})
    return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=10)


engine = _make_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def _reachable(eng, tries, wait):
    for i in range(tries):
        try:
            with eng.connect() as c:
                c.exec_driver_sql("SELECT 1")
            return True
        except Exception as e:                       # noqa: BLE001 - any failure to connect counts
            log.warning("database not reachable (try %d of %d): %s", i + 1, tries, type(e).__name__)
            if i + 1 < tries:
                time.sleep(wait)
    return False


def ensure_database(tries=None, wait=None):
    """The configured database, or, when it cannot be reached at start-up (a free Render database expires 30 days
    after it is made, for example), a temporary SQLite file, so the site stays up instead of failing its health
    check. The administrator's pages say so (settings.db_temporary); the data in it lasts until the server restarts."""
    global engine
    tries = tries if tries is not None else _env_int("DB_CONNECT_TRIES", 6)
    wait = wait if wait is not None else 5.0
    if settings.database_url.startswith("sqlite") or _reachable(engine, tries, wait):
        return engine
    path = Path(tempfile.gettempdir()) / "campusforge-temporary.db"
    log.error("the database could not be reached: running on a temporary copy at %s", path)
    engine = _make_engine("sqlite:///" + str(path))
    SessionLocal.configure(bind=engine)
    settings.db_temporary = True
    return engine


# ---------------------------------------------------------------- passwords and sessions
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return "scrypt$16384$8$1$" + salt.hex() + "$" + dk.hex()


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, digest = stored.split("$")
        dk = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=len(digest) // 2)
        return hmac.compare_digest(dk.hex(), digest)
    except (ValueError, TypeError):
        return False


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_digest(token: str) -> str:
    key = (settings.secret_key or "campusforge-session").encode("utf-8")
    return hmac.new(key, token.encode("utf-8"), hashlib.sha256).hexdigest()


# ---------------------------------------------------------------- roles and permissions
STAFF = ("admin", "supervisor")
ROLES = ("ideas", "student", "supervisor", "admin")   # "ideas": a student who can only write and send project ideas
STUDENT_ROLES = ("ideas", "student")
IDEA_STATUSES = ("new", "review", "accepted", "changes", "declined")
# Everything a supervisor can be allowed to use. Administrators have all of them; adding supervisors, changing their
# permissions and administrator accounts stay with administrators.
PERMISSIONS = ("projects", "ai", "discover", "sustain",                          # research and projects
               "ideas_view", "ideas_review", "ideas_delete", "submissions",      # students' ideas and projects
               "student_page", "students", "catalog")                           # running the platform
PERMISSION_NEEDS = {"ai": ("projects",), "discover": ("projects",), "sustain": ("projects",),
                    "ideas_review": ("ideas_view",), "ideas_delete": ("ideas_view",)}
STUDENT_PERMISSIONS = ("projects", "ai", "discover", "sustain")
# what a supervisor without a saved choice can do: the same as before permissions existed
SUPERVISOR_DEFAULT = ("projects", "ai", "discover", "sustain", "ideas_view", "ideas_review", "submissions")


def clean_permissions(values) -> list:
    """Known permissions only, in catalogue order, with what each one needs (reviewing ideas needs seeing them)."""
    want = {v for v in (values or ()) if v in PERMISSIONS}
    for p in list(want):
        want.update(PERMISSION_NEEDS.get(p, ()))
    return [p for p in PERMISSIONS if p in want]


def permissions_of(user) -> list:
    if user.role == "admin":
        return list(PERMISSIONS)
    if user.role == "supervisor":
        return clean_permissions(user.permissions) if isinstance(user.permissions, list) else list(SUPERVISOR_DEFAULT)
    if user.role == "student":
        return list(STUDENT_PERMISSIONS)
    return []


def has_perm(user, perm: str) -> bool:
    return perm in permissions_of(user)


def manages_catalog(user) -> bool:
    """Administrators, and supervisors allowed to, work on the organisation's shared catalog itself."""
    return user.role == "admin" or (user.role == "supervisor" and has_perm(user, "catalog"))


# ---------------------------------------------------------------- document access rules
SEGMENT = re.compile(r"^[A-Za-z0-9_.~:@+\-]{1,200}$")


def valid_path(path: str) -> bool:
    parts = path.split("/")
    return 1 <= len(parts) <= 15 and all(SEGMENT.match(p) for p in parts)


def org_alias(path: str, user) -> str:
    """Administrators and catalog managers read and write the shared reference catalog through their own workspace path."""
    if manages_catalog(user):
        for name in ("catalog", "categories"):
            if path == "data/users/" + user.id + "/" + name:
                return "org/" + name
    return path


def can_read(user, path: str) -> bool:
    if user.role == "ideas":
        return False
    parts = path.split("/")
    if parts[0] == "data":
        return len(parts) >= 4 and parts[1] == "users" and parts[2] == user.id
    if parts[0] == "submissions":
        return len(parts) == 2 and (parts[1] == user.id or has_perm(user, "submissions"))
    if parts[0] == "org":
        return len(parts) == 2
    return False


def can_write(user, path: str) -> bool:
    if user.role == "ideas":
        return False
    parts = path.split("/")
    if parts[0] == "data":
        if len(parts) >= 4 and parts[3].startswith("p_") and not has_perm(user, "projects"):
            return False   # project documents need the projects permission
        return len(parts) >= 4 and parts[1] == "users" and parts[2] == user.id
    if parts[0] == "submissions":
        return len(parts) == 2 and parts[1] == user.id
    if parts[0] == "org":
        return len(parts) == 2 and (user.role == "admin" or (parts[1] in ("catalog", "categories") and manages_catalog(user)))
    return False
