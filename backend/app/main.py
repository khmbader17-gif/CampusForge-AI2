"""CampusForge AI API: accounts, private workspaces, supervisor submissions, the students' idea page, FGAR engine and
Claude services."""
from __future__ import annotations

import base64
import binascii
import copy
import gzip
import hashlib
import json
import re
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from . import ai
from .core import (IDEA_STATUSES, PERMISSIONS, ROLES, SEED, STUDENT_ROLES, AIRequest, AuditLog, Base, Document, Idea, SessionLocal,
                   SessionToken, User, add_missing_columns, can_read, can_write, clean_permissions, ensure_database, has_perm, hash_password,
                   manages_catalog, new_token, org_alias, permissions_of, settings, token_digest, utcnow, valid_path, verify_password)
from .fgar.engine import (VERSION, Context, analyze, analyze_project, build_graph, clone_analysis, compare_states, gap_report,
                          parse_project_text, propagate, reconfigure, validate)
from .fgar.salvage import merge_catalog

COOKIE = "cf_session"
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[A-Za-z0-9.\-]{1,190}\.[A-Za-z]{2,}$")
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline' https://cdnjs.cloudflare.com; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src https://fonts.gstatic.com; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")


def upgrade_catalog_data(data) -> bool:
    """Identical to upgradeCatalog in the web client: a saved catalog keeps every edit and only gains the parts added
    after its version (2: every kind of project, 3: speech recognition in web pages and apps) and, from version 1,
    the new capability keys of the original parts. Returns True when the document changed."""
    items = data.get("items") if isinstance(data, dict) else None
    target = int(SEED.get("CATALOG_VERSION") or 1)
    version = int(data.get("version") or 1) if isinstance(data, dict) else 1
    if not isinstance(items, list) or version >= target:
        return False
    seed = {r["id"]: r for r in SEED["CATALOG"]}
    have = {r.get("id") for r in items if isinstance(r, dict)}
    if version < 2:
        for r in items:
            s0 = seed.get(r.get("id")) if isinstance(r, dict) else None
            if not s0 or not isinstance(r.get("provides"), dict):
                continue
            for k in SEED.get("V2_KEYS") or []:
                if k in s0["provides"] and k not in r["provides"]:
                    r["provides"][k] = list(s0["provides"][k])
    items.extend(copy.deepcopy(s0) for s0 in SEED["CATALOG"] if int(s0.get("since") or 1) > version and s0["id"] not in have)
    data["version"] = target
    return True


def upgrade_categories_data(data) -> bool:
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return False
    ids = {c.get("id") for c in items if isinstance(c, dict)}
    new = [copy.deepcopy(c) for c in SEED["CATEGORIES"] if c["id"] not in ids]
    items.extend(new)
    return bool(new)


def upgrade_documents(db):
    """Brings every saved catalog and category list (the organisation's and each user's) to the current version."""
    for row in db.scalars(select(Document).where(Document.doc_id.in_(("catalog", "categories")))).all():
        if not (row.collection == "org" or row.collection.startswith("data/users/")):
            continue
        data = copy.deepcopy(row.data)
        if (upgrade_catalog_data if row.doc_id == "catalog" else upgrade_categories_data)(data):
            row.data, row.version = data, (row.version or 0) + 1
    db.commit()


def init_database():
    eng = ensure_database()
    Base.metadata.create_all(eng)
    add_missing_columns(eng)
    with SessionLocal() as db:
        if settings.admin_email and settings.admin_password:
            u = db.scalar(select(User).where(User.email == settings.admin_email))
            if not u:
                db.add(User(email=settings.admin_email, name=settings.admin_name, password_hash=hash_password(settings.admin_password), role="admin", status="active"))
            elif u.role != "admin" or u.status != "active":
                u.role, u.status = "admin", "active"
            db.commit()
        for name, payload in (("catalog", {"items": SEED["CATALOG"]}), ("categories", {"items": SEED["CATEGORIES"]})):
            if not db.get(Document, "org/" + name):
                if name == "catalog":
                    payload = dict(payload, version=SEED.get("CATALOG_VERSION") or 1)
                db.add(Document(path="org/" + name, collection="org", doc_id=name, owner_id=None, data=payload, version=1))
                db.commit()
        upgrade_documents(db)


@asynccontextmanager
async def lifespan(_app):
    init_database()
    yield


app = FastAPI(title="CampusForge AI", version=VERSION, docs_url="/api/reference", redoc_url=None, openapi_url="/api/openapi.json", lifespan=lifespan)


@app.middleware("http")
async def guard(request: Request, call_next):
    if request.url.path.startswith("/api/") and request.method in ("POST", "PUT", "PATCH", "DELETE") and request.headers.get("x-requested-with") != "CampusForge":
        return JSONResponse({"detail": {"code": "csrf", "message": "Missing X-Requested-With header"}}, status_code=403)
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if not request.url.path.startswith("/api/reference"):
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Content-Security-Policy", CSP)
    return response


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def fail(status, code, message=None):
    raise HTTPException(status, detail={"code": code, "message": message or code})


def current_user(request: Request, db=Depends(get_db)) -> User:
    token = request.cookies.get(COOKIE)
    if not token:
        fail(401, "unauthorized")
    s = db.get(SessionToken, token_digest(token))
    if not s or s.expires_ts < int(time.time()):
        fail(401, "unauthorized")
    u = db.get(User, s.user_id)
    if not u or u.status != "active":
        fail(401, "unauthorized")
    return u


def platform_user(user=Depends(current_user)):
    """Every signed-in account except students limited to the students' page: they can only write and send ideas."""
    if user.role == "ideas":
        fail(403, "ideas_only")
    return user


def require_perm(perm):
    """An account allowed to use one part of the platform: administrators always, supervisors when an administrator
    gave them the permission, full-platform students for their own projects, research and Claude features."""
    def dependency(user=Depends(current_user)):
        if not has_perm(user, perm):
            fail(403, "no_permission")
        return user
    return dependency


def project_user(user=Depends(platform_user)):
    if not has_perm(user, "projects"):
        fail(403, "no_permission")
    return user


def account_manager(user=Depends(current_user)):
    """Administrators manage every account; supervisors allowed to manage students manage student accounts only."""
    if user.role != "admin" and not (user.role == "supervisor" and has_perm(user, "students")):
        fail(403, "no_permission")
    return user


def check_target(manager, target):
    """A supervisor's changes reach student accounts only, never staff accounts (their own included)."""
    if manager.role != "admin" and target.role not in STUDENT_ROLES:
        fail(403, "no_permission")


# ---------------------------------------------------------------- the students' page, as the administrator sets it
PAGE_PATH = "org/student_page"
SIGNUP_POLICIES = ("open", "approve", "closed")   # students sign up and sign in at once | an administrator approves | accounts are created by an administrator
NEW_ROLES = ("ideas", "student")                  # what a new account can do: send ideas only | use the whole platform (a fair's judges try everything)
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_text(s: str) -> str:
    return CONTROL.sub("", (s or "").replace("\r\n", "\n").replace("\r", "\n"))


def student_page(db) -> dict:
    """Whether ideas are accepted, the message students see, who creates student accounts and what a new account can
    do. Until an administrator saves the page, accounts follow ALLOW_SIGNUP and AUTO_APPROVE_SIGNUPS, and send ideas only."""
    row = db.get(Document, PAGE_PATH)
    d = row.data if row and isinstance(row.data, dict) else {}
    signup = d.get("signup") if d.get("signup") in SIGNUP_POLICIES else (
        "closed" if not settings.allow_signup else "open" if settings.auto_approve else "approve")
    message = d.get("message") if isinstance(d.get("message"), str) else ""
    new_role = d.get("newRole") if d.get("newRole") in NEW_ROLES else "ideas"
    return {"open": d.get("open") is not False, "message": message[:2000], "signup": signup, "newRole": new_role, "saved": bool(row)}


def public_user(u: User, full=False):
    d = {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "status": u.status, "institution": u.institution or "", "country": u.country or "",
         "permissions": permissions_of(u)}
    if full:
        d["createdAt"] = u.created_at.isoformat() if u.created_at else None
        d["lastLogin"] = u.last_login.isoformat() if u.last_login else None
    return d


def audit(db, user_id, action, detail=None):
    db.add(AuditLog(at_ts=int(time.time()), user_id=user_id, action=action, detail=detail))
    db.commit()


_attempts = defaultdict(deque)
_lock = threading.Lock()


def throttle(key, limit=10, window=900):
    now = time.time()
    with _lock:
        q = _attempts[key]
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= limit:
            fail(429, "too_many_attempts")
        q.append(now)


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def start_session(db, user, response: Response):
    token = new_token()
    now = int(time.time())
    db.add(SessionToken(token_hash=token_digest(token), user_id=user.id, created_ts=now, expires_ts=now + settings.session_days * 86400))
    user.last_login = utcnow()
    db.commit()
    response.set_cookie(COOKIE, token, max_age=settings.session_days * 86400, httponly=True, samesite="lax", secure=settings.cookie_secure, path="/")


# ---------------------------------------------------------------- public and account endpoints
@app.get("/api/config")
def public_config(db=Depends(get_db)):
    signup = student_page(db)["signup"]
    return {"institution": settings.institution_name, "allowSignup": signup != "closed", "allowedDomains": settings.allowed_domains,
            "autoApprove": signup == "open", "ai": ai.available(), "webSearch": ai.web_active(), "engine": VERSION,
            "db": "temporary" if settings.db_temporary else "ok"}


class RegisterIn(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(min_length=8, max_length=200)
    name: str = Field(min_length=1, max_length=120)
    institution: str = Field(default="", max_length=160)
    country: str = Field(default="", max_length=2)


@app.post("/api/auth/register")
def register(body: RegisterIn, request: Request, response: Response, db=Depends(get_db)):
    # a whole venue or campus often reaches the server from one public address (a fair's Wi-Fi, a university network),
    # so the limit per address is generous; each account keeps its own, stricter limit at sign-in
    throttle("register:" + client_ip(request), limit=60)
    page = student_page(db)
    signup = page["signup"]
    if signup == "closed":
        fail(403, "signup_closed")
    email = body.email.strip().lower()
    if not EMAIL_RE.match(email):
        fail(400, "bad_email")
    first = (db.scalar(select(func.count()).select_from(User)) or 0) == 0 and not settings.admin_email
    domain = email.split("@", 1)[1]
    if settings.allowed_domains and not first and not any(domain == d or domain.endswith("." + d) for d in settings.allowed_domains):
        fail(400, "domain_not_allowed")
    if db.scalar(select(User).where(User.email == email)):
        fail(409, "email_taken")
    # new students send ideas only, unless the administrator opened the whole platform to new accounts (a fair);
    # an administrator can change any account's role later
    role = "admin" if first else page["newRole"]
    status = "active" if (first or signup == "open") else "pending"
    u = User(email=email, name=body.name.strip(), password_hash=hash_password(body.password), role=role, status=status,
             institution=body.institution.strip(), country=body.country.strip().upper()[:2])
    db.add(u)
    db.commit()
    audit(db, u.id, "register", {"role": role, "status": status})
    if status != "active":
        return {"pending": True}
    start_session(db, u, response)
    return {"user": public_user(u)}


class LoginIn(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(max_length=200)


@app.post("/api/auth/login")
def login(body: LoginIn, request: Request, response: Response, db=Depends(get_db)):
    email = body.email.strip().lower()
    throttle("login:" + email)
    throttle("ip:" + client_ip(request), limit=120)
    u = db.scalar(select(User).where(User.email == email))
    if not u or not verify_password(body.password, u.password_hash):
        fail(401, "bad_credentials")
    if u.status == "pending":
        fail(403, "pending")
    if u.status != "active":
        fail(403, "suspended")
    start_session(db, u, response)
    audit(db, u.id, "login")
    return {"user": public_user(u)}


@app.post("/api/auth/logout")
def logout(request: Request, response: Response, db=Depends(get_db)):
    token = request.cookies.get(COOKIE)
    if token:
        s = db.get(SessionToken, token_digest(token))
        if s:
            db.delete(s)
            db.commit()
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


class PasswordIn(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(min_length=8, max_length=200)


@app.post("/api/auth/password")
def change_password(body: PasswordIn, user=Depends(current_user), db=Depends(get_db)):
    if not verify_password(body.current, user.password_hash):
        fail(400, "bad_credentials")
    u = db.get(User, user.id)
    u.password_hash = hash_password(body.new)
    db.commit()
    audit(db, user.id, "password")
    return {"ok": True}


@app.get("/api/me")
def me(user=Depends(current_user)):
    return public_user(user)


@app.get("/api/users/profiles")
def profiles(ids: str = "", user=Depends(platform_user), db=Depends(get_db)):
    wanted = [i for i in ids.split(",") if i][:200]
    if not has_perm(user, "submissions"):
        wanted = [i for i in wanted if i == user.id]
    rows = db.scalars(select(User).where(User.id.in_(wanted))).all() if wanted else []
    return {"profiles": {u.id: {"id": u.id, "name": u.name} for u in rows}}


@app.get("/api/admin/users")
def list_users(manager=Depends(account_manager), db=Depends(get_db)):
    q = select(User).order_by(User.created_at)
    if manager.role != "admin":
        q = q.where(User.role.in_(STUDENT_ROLES))
    return {"users": [public_user(u, full=True) for u in db.scalars(q).all()]}


def checked_permissions(values):
    if any(v not in PERMISSIONS for v in values):
        fail(400, "bad_permission")
    return clean_permissions(values)


class UserPatch(BaseModel):
    role: str | None = None
    status: str | None = None
    name: str | None = Field(default=None, max_length=120)
    permissions: list[str] | None = Field(default=None, max_length=40)


@app.patch("/api/admin/users/{uid}")
def patch_user(uid: str, body: UserPatch, manager=Depends(account_manager), db=Depends(get_db)):
    u = db.get(User, uid)
    if not u:
        fail(404, "not_found")
    check_target(manager, u)
    if body.role and body.role not in ROLES:
        fail(400, "bad_role")
    if body.status and body.status not in ("active", "pending", "suspended"):
        fail(400, "bad_status")
    if manager.role != "admin" and ((body.role and body.role not in STUDENT_ROLES) or body.permissions is not None):
        fail(403, "no_permission")   # only administrators make supervisors and administrators, or change permissions
    role = body.role or u.role
    if body.permissions is not None and role != "supervisor":
        fail(400, "not_supervisor")
    perms = checked_permissions(body.permissions) if body.permissions is not None else None
    demoting = (body.role and body.role != "admin") or (body.status and body.status != "active")
    if u.role == "admin" and demoting:
        admins = db.scalar(select(func.count()).select_from(User).where(User.role == "admin", User.status == "active")) or 0
        if admins <= 1:
            fail(400, "last_admin")
    if body.role and body.role != u.role:
        u.role = body.role
        u.permissions = None   # a new supervisor starts with the default permissions until they are chosen
    if perms is not None:
        u.permissions = perms
    if body.status:
        u.status = body.status
        if body.status != "active":
            for s in db.scalars(select(SessionToken).where(SessionToken.user_id == u.id)).all():
                db.delete(s)
    if body.name:
        u.name = body.name.strip()
    db.commit()
    audit(db, manager.id, "user_update", {"user": uid, "role": body.role, "status": body.status, "permissions": perms})
    return public_user(u, full=True)


class UserCreate(BaseModel):
    email: str = Field(max_length=255)
    name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=8, max_length=200)
    role: str = "ideas"
    permissions: list[str] | None = Field(default=None, max_length=40)


@app.post("/api/admin/users")
def create_user(body: UserCreate, manager=Depends(account_manager), db=Depends(get_db)):
    email = body.email.strip().lower()
    if not EMAIL_RE.match(email):
        fail(400, "bad_email")
    if body.role not in ROLES:
        fail(400, "bad_role")
    if manager.role != "admin" and (body.role not in STUDENT_ROLES or body.permissions is not None):
        fail(403, "no_permission")
    if body.permissions is not None and body.role != "supervisor":
        fail(400, "not_supervisor")
    perms = checked_permissions(body.permissions) if body.permissions is not None else None
    if db.scalar(select(User).where(User.email == email)):
        fail(409, "email_taken")
    u = User(email=email, name=body.name.strip(), password_hash=hash_password(body.password), role=body.role, status="active", permissions=perms)
    db.add(u)
    db.commit()
    audit(db, manager.id, "user_create", {"user": u.id, "role": body.role, "permissions": perms})
    return public_user(u, full=True)


class PasswordReset(BaseModel):
    password: str = Field(min_length=8, max_length=200)


@app.post("/api/admin/users/{uid}/password")
def reset_password(uid: str, body: PasswordReset, manager=Depends(account_manager), db=Depends(get_db)):
    """Sets a new temporary password, for someone who forgot theirs; the account's other sessions end."""
    u = db.get(User, uid)
    if not u:
        fail(404, "not_found")
    check_target(manager, u)
    u.password_hash = hash_password(body.password)
    if u.id != manager.id:
        for s in db.scalars(select(SessionToken).where(SessionToken.user_id == u.id)).all():
            db.delete(s)
    db.commit()
    audit(db, manager.id, "password_reset", {"user": uid})
    return {"ok": True}


# ---------------------------------------------------------------- the students' page: write an idea and send it
IDEAS_PER_DAY = 10


def idea_out(i: Idea, author=None, with_author=False):
    d = {"id": i.id, "title": i.title, "description": i.description, "status": i.status, "reply": i.reply or "",
         "createdAt": i.created_ts * 1000, "reviewedAt": i.reviewed_ts * 1000 if i.reviewed_ts else None}
    if with_author:
        d["author"] = ({"id": author.id, "name": author.name, "email": author.email, "role": author.role, "status": author.status,
                        "institution": author.institution or ""} if author else {"id": i.author_id, "name": "", "email": "", "role": "", "status": "", "institution": ""})
    return d


@app.get("/api/ideas/page")
def ideas_page(user=Depends(current_user), db=Depends(get_db)):
    page = student_page(db)
    return {"open": page["open"], "message": page["message"]}


@app.get("/api/ideas/mine")
def my_ideas(user=Depends(current_user), db=Depends(get_db)):
    rows = db.scalars(select(Idea).where(Idea.author_id == user.id).order_by(Idea.created_ts.desc())).all()
    return {"ideas": [idea_out(i) for i in rows]}


class IdeaIn(BaseModel):
    title: str = Field(max_length=400)
    description: str = Field(max_length=12000)


@app.post("/api/ideas")
def send_idea(body: IdeaIn, user=Depends(current_user), db=Depends(get_db)):
    if user.role not in ("ideas", "student"):
        fail(403, "forbidden")
    if not student_page(db)["open"]:
        fail(403, "ideas_closed")
    title, desc = " ".join(clean_text(body.title).split()), clean_text(body.description).strip()
    if not 3 <= len(title) <= 160:
        fail(400, "bad_title")
    if not 20 <= len(desc) <= 6000:
        fail(400, "bad_description")
    since = int(time.time()) - 86400
    if (db.scalar(select(func.count()).select_from(Idea).where(Idea.author_id == user.id, Idea.created_ts >= since)) or 0) >= IDEAS_PER_DAY:
        fail(429, "too_many_ideas")
    i = Idea(author_id=user.id, title=title, description=desc, status="new", reply="", created_ts=int(time.time()))
    db.add(i)
    db.commit()
    audit(db, user.id, "idea_submit", {"idea": i.id})
    return idea_out(i)


@app.get("/api/admin/ideas")
def all_ideas(staff=Depends(require_perm("ideas_view")), db=Depends(get_db)):
    rows = db.scalars(select(Idea).order_by(Idea.created_ts.desc())).all()
    ids = {i.author_id for i in rows}
    authors = {u.id: u for u in db.scalars(select(User).where(User.id.in_(ids))).all()} if ids else {}
    return {"ideas": [idea_out(i, authors.get(i.author_id), True) for i in rows], "page": student_page(db)}


class IdeaReview(BaseModel):
    status: str | None = None
    reply: str | None = Field(default=None, max_length=4000)


@app.patch("/api/admin/ideas/{iid}")
def review_idea(iid: str, body: IdeaReview, staff=Depends(require_perm("ideas_review")), db=Depends(get_db)):
    i = db.get(Idea, iid)
    if not i:
        fail(404, "not_found")
    if body.status is not None and body.status not in IDEA_STATUSES:
        fail(400, "bad_status")
    if body.status is not None:
        i.status = body.status
    if body.reply is not None:
        i.reply = clean_text(body.reply).strip()
    i.reviewed_ts, i.reviewed_by = int(time.time()), staff.id
    db.commit()
    audit(db, staff.id, "idea_review", {"idea": iid, "status": i.status})
    return idea_out(i, db.get(User, i.author_id), True)


@app.delete("/api/admin/ideas/{iid}")
def delete_idea(iid: str, admin=Depends(require_perm("ideas_delete")), db=Depends(get_db)):
    i = db.get(Idea, iid)
    if i:
        db.delete(i)
        db.commit()
        audit(db, admin.id, "idea_delete", {"idea": iid})
    return {"ok": True}


class PageIn(BaseModel):
    open: bool = True
    message: str = Field(default="", max_length=2000)
    signup: str = "open"
    newRole: str = "ideas"


@app.put("/api/admin/student-page")
def save_student_page(body: PageIn, admin=Depends(require_perm("student_page")), db=Depends(get_db)):
    if body.signup not in SIGNUP_POLICIES:
        fail(400, "bad_signup")
    if body.newRole not in NEW_ROLES:
        fail(400, "bad_role")
    data = {"open": bool(body.open), "message": clean_text(body.message).strip(), "signup": body.signup, "newRole": body.newRole}
    row = db.get(Document, PAGE_PATH)
    if row:
        row.data, row.version, row.owner_id = data, (row.version or 0) + 1, admin.id
    else:
        db.add(Document(path=PAGE_PATH, collection="org", doc_id="student_page", owner_id=admin.id, data=data, version=1))
    db.commit()
    audit(db, admin.id, "student_page", {"open": data["open"], "signup": data["signup"], "newRole": data["newRole"]})
    return student_page(db)


# ---------------------------------------------------------------- document store (same paths as the Claude version)
def _current_items(data):
    """Catalog items at the current version; a document saved later by an older client is upgraded in memory."""
    if int(data.get("version") or 1) < int(SEED.get("CATALOG_VERSION") or 1):
        data = copy.deepcopy(data)
        upgrade_catalog_data(data)
    return data["items"]


def effective_catalog(db, user):
    if not manages_catalog(user):
        row = db.get(Document, "data/users/" + user.id + "/catalog")
        if row and isinstance((row.data or {}).get("items"), list):
            return _current_items(row.data)
    row = db.get(Document, "org/catalog")
    if row and isinstance((row.data or {}).get("items"), list):
        return _current_items(row.data)
    return SEED["CATALOG"]


def server_check(project, catalog):
    try:
        st = project.get("current") or {}
        ctx = Context(merge_catalog(catalog, project), overrides=st.get("overrides"), owned=project.get("owned"))
        v = validate(project, st.get("config") or {"assign": {}, "aux": []}, ctx, None)
        m = v["metrics"]
        return {"valid": v["valid"], "violations": sorted({x["code"] for x in v["violations"]}), "cost": m["cost"], "days": m["days"],
                "coverage": m["coverage"], "engine": VERSION, "at": int(time.time() * 1000)}
    except Exception as exc:  # malformed project JSON
        return {"error": type(exc).__name__}


@app.get("/api/store")
def store_list(collection: str, user=Depends(platform_user), db=Depends(get_db)):
    if not valid_path(collection):
        fail(400, "bad_path")
    if collection == "data/users/" + user.id:
        docs = {r.doc_id: r.data for r in db.scalars(select(Document).where(Document.collection == collection)).all()}
        org = {r.doc_id: r.data for r in db.scalars(select(Document).where(Document.collection == "org")).all()}
        for name in ("catalog", "categories"):
            if manages_catalog(user) or name not in docs:
                if name in org:
                    docs[name] = org[name]
                else:
                    docs.pop(name, None)
        return {"docs": [{"id": k, "data": v} for k, v in docs.items()]}
    if collection == "submissions":
        q = select(Document).where(Document.collection == "submissions")
        if not has_perm(user, "submissions"):
            q = q.where(Document.doc_id == user.id)
        return {"docs": [{"id": r.doc_id, "data": r.data} for r in db.scalars(q).all()]}
    fail(403, "forbidden")


@app.get("/api/store/doc")
def store_get(path: str, user=Depends(platform_user), db=Depends(get_db)):
    if not valid_path(path):
        fail(400, "bad_path")
    real = org_alias(path, user)
    if not can_read(user, real):
        fail(403, "forbidden")
    row = db.get(Document, real)
    if not row and real.startswith("data/users/" + user.id + "/") and real.rsplit("/", 1)[1] in ("catalog", "categories"):
        row = db.get(Document, "org/" + real.rsplit("/", 1)[1])
    return {"exists": bool(row), "data": row.data if row else None, "version": row.version if row else 0}


class DocIn(BaseModel):
    data: dict


@app.put("/api/store/doc")
def store_put(path: str, body: DocIn, user=Depends(platform_user), db=Depends(get_db)):
    if not valid_path(path):
        fail(400, "bad_path")
    real = org_alias(path, user)
    if not can_write(user, real):
        fail(403, "forbidden")
    data = body.data
    if len(json.dumps(data)) > 1_000_000:
        fail(413, "too_large")
    if real.startswith("submissions/"):
        catalog = effective_catalog(db, user)
        for entry in (data.get("projects") or {}).values():
            if isinstance(entry, dict) and isinstance(entry.get("project"), dict):
                entry["serverCheck"] = server_check(entry["project"], catalog)
        data["author"] = user.id
    row = db.get(Document, real)
    if row:
        row.data, row.version, row.owner_id = data, (row.version or 0) + 1, user.id
    else:
        row = Document(path=real, collection=real.rsplit("/", 1)[0], doc_id=real.rsplit("/", 1)[1], owner_id=user.id, data=data, version=1)
        db.add(row)
    db.commit()
    if real.startswith(("submissions/", "org/")):
        audit(db, user.id, "submit" if real.startswith("submissions/") else "catalog_update", {"path": real})
    return {"ok": True, "version": row.version}


@app.delete("/api/store/doc")
def store_delete(path: str, user=Depends(platform_user), db=Depends(get_db)):
    if not valid_path(path):
        fail(400, "bad_path")
    real = org_alias(path, user)
    if not can_write(user, real):
        fail(403, "forbidden")
    row = db.get(Document, real)
    if row:
        db.delete(row)
        db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- FGAR engine API
class EngineIn(BaseModel):
    project: dict
    config: dict | None = None
    changes: list[dict] | None = None
    mode: str = "adaptive"
    weights: dict | None = None
    top: int = Field(default=10, ge=1, le=100)


def _engine(fn):
    try:
        return fn()
    except HTTPException:
        raise
    except Exception as exc:
        fail(422, "bad_project", type(exc).__name__ + ": " + str(exc)[:200])


def _clean(item):
    return {k: item[k] for k in ("config", "valid", "violations", "metrics", "fnStates", "signature", "score", "breakdown", "rank") if k in item}


@app.post("/api/engine/validate")
def engine_validate(body: EngineIn, user=Depends(project_user), db=Depends(get_db)):
    def run():
        p, st = body.project, body.project.get("current") or {}
        ctx = Context(merge_catalog(effective_catalog(db, user), p), overrides=st.get("overrides"), owned=p.get("owned"))
        return validate(p, body.config or st.get("config"), ctx, None)
    return _engine(run)


@app.post("/api/engine/analyze")
def engine_analyze(body: EngineIn, user=Depends(project_user), db=Depends(get_db)):
    def run():
        _ctx, g, A = analyze_project(body.project, merge_catalog(effective_catalog(db, user), body.project))
        rep = gap_report(body.project, g, A)
        return {"summary": rep["summary"], "functions": rep["fns"], "components": rep["comps"], "resources": rep["resources"],
                "cycles": rep["cycles"], "nodes": len(g.nodes), "edges": len(g.edges), "engine": VERSION}
    return _engine(run)


@app.post("/api/engine/event")
def engine_event(body: EngineIn, user=Depends(project_user), db=Depends(get_db)):
    def run():
        p = body.project
        ctx, g, A = analyze_project(p, merge_catalog(effective_catalog(db, user), p))
        changes = [{"res": c["res"], "from": ctx.status_of(c["res"]), "to": c.get("to", "UNAVAILABLE")} for c in (body.changes or [])]
        for c in changes:
            ctx.set_status(c["res"], c["to"])
        r = propagate(g, A, changes, ctx)
        full = analyze(g, ctx)
        rep = gap_report(p, g, A)
        return {"result": {k: r[k] for k in ("audit", "changed", "examined", "evaluated", "seeds", "watchers", "outside", "ms", "total")},
                "identical": not compare_states(A["states"], full["states"]), "fullEvaluated": full["evaluated"], "summary": rep["summary"]}
    return _engine(run)


@app.post("/api/engine/reconfigure")
def engine_reconfigure(body: EngineIn, user=Depends(project_user), db=Depends(get_db)):
    def run():
        p = body.project
        ctx, _g, A = analyze_project(p, merge_catalog(effective_catalog(db, user), p))
        rc = reconfigure(p, (p.get("current") or {}).get("config"), ctx, mode=body.mode if body.mode in ("adaptive", "global") else "adaptive",
                         analysis=A, weights=body.weights, max_domain=6 if body.mode == "global" else None)
        return {"valid": [_clean(x) for x in rc["valid"][:body.top]], "validCount": rc["validCount"], "rejected": [_clean(x) for x in rc["rejected"]],
                "rejectedCount": rc["rejectedCount"], "rejectionStats": rc["rejectionStats"], "unresolved": rc["unresolved"],
                "strategy": rc["strategy"], "explored": rc["explored"], "free": rc["free"], "ms": rc["ms"]}
    return _engine(run)


class ParseIn(BaseModel):
    text: str = Field(max_length=8000)


@app.post("/api/engine/parse")
def engine_parse(body: ParseIn, user=Depends(project_user)):
    return parse_project_text(body.text, SEED["LEXICON"])


# ---------------------------------------------------------------- Claude services
class ImageIn(BaseModel):
    media_type: str = Field(pattern=r"^image/(jpeg|png|gif|webp)$")
    data: str = Field(max_length=3_000_000)


class AIIn(BaseModel):
    prompt: str = Field(max_length=60000)
    tier: str = "default"
    purpose: str = "generic"
    images: list[ImageIn] = Field(default_factory=list, max_length=6)
    require_web: bool = False   # a live web search or no answer at all (global discovery), never one from memory alone


# which permission each Claude service needs: research with web search, the Sustainability Studio, help inside projects
AI_PERMISSION = {"discovery": "discover", "novelty": "discover", "idea": "discover", "sustain": "sustain", "inspire": "sustain", "parts": "ai", "extract": "ai", "generic": "ai"}
LIMITS_PATH = "sys/ai_limits"   # under sys/: the document store never serves it
MAX_LIMIT = 100000


def ai_limits(db) -> dict:
    """AI requests allowed in 24 hours, per account and for the whole server (0: no limit). The administrator's saved
    choice wins over AI_DAILY_LIMIT and AI_DAILY_TOTAL, so it can change during a fair without a redeploy."""
    row = db.get(Document, LIMITS_PATH)
    d = row.data if row and isinstance(row.data, dict) else {}
    pick = lambda k, default: d[k] if isinstance(d.get(k), int) and not isinstance(d.get(k), bool) and 0 <= d[k] <= MAX_LIMIT else default
    return {"perUser": pick("perUser", settings.ai_daily_limit), "total": pick("total", settings.ai_daily_total), "saved": bool(row)}


def _count_ai(db, since, user_id=None):
    """Requests that count against a limit: answered or still running. A request the AI service refused (no credit,
    a rejected key) does not use up anyone's allowance."""
    q = select(func.count()).select_from(AIRequest).where(AIRequest.at_ts >= since, AIRequest.error.is_(None))
    if user_id:
        q = q.where(AIRequest.user_id == user_id)
    return db.scalar(q) or 0


@app.post("/api/ai/json")
def ai_json(body: AIIn, user=Depends(platform_user), db=Depends(get_db)):
    if not ai.available():
        fail(503, "sampling_disabled")
    purpose = body.purpose if body.purpose in AI_PERMISSION else "generic"
    if not has_perm(user, AI_PERMISSION[purpose]):
        fail(403, "no_permission")
    need_web = body.require_web and purpose in ai.WEB_PURPOSES
    if need_web and not ai.web_allowed():   # refused before it counts against anyone's allowance
        fail(409, "web_setting_off" if not settings.web_search else "web_search_disabled")
    since = int(time.time()) - 86400
    limits = ai_limits(db)
    if limits["perUser"] and _count_ai(db, since, user.id) >= limits["perUser"]:
        fail(429, "daily_limit")
    if limits["total"] and _count_ai(db, since) >= limits["total"]:
        fail(429, "daily_total")
    for im in body.images:
        try:
            raw = base64.b64decode(im.data, validate=True)
        except (binascii.Error, ValueError):
            fail(422, "bad_image")
        if len(raw) > 2_200_000:
            fail(413, "image_too_large")
    images = [im.model_dump() for im in body.images]
    row = AIRequest(at_ts=int(time.time()), user_id=user.id, purpose=purpose, model=ai.model_for(body.tier))
    db.add(row)
    db.commit()
    row_id = row.id

    def on_usage(final, model):
        usage = getattr(final, "usage", None)
        with SessionLocal() as s:
            r = s.get(AIRequest, row_id)
            if r:
                r.model = model
                r.input_tokens += int(getattr(usage, "input_tokens", 0) or 0)
                r.output_tokens += int(getattr(usage, "output_tokens", 0) or 0)
                stu = getattr(usage, "server_tool_use", None)
                r.web_searches += int(getattr(stu, "web_search_requests", 0) or 0) if stu else 0
                r.ok = 1
                s.commit()

    def failed(code):
        ai.mark_error(code)
        with SessionLocal() as s:
            r = s.get(AIRequest, row_id)
            if r:
                r.ok, r.error = 0, code[:40]
                s.commit()

    def gen():
        try:
            yield from ai.with_heartbeat(ai.stream_answer(body.prompt, body.tier, purpose, on_usage, images, require_web=need_web))
            ai.mark_ok()
        except Exception as exc:  # reported in-band because the response has already started
            code = ai.error_code(exc)
            failed(code)
            yield ai.ERROR_MARK + code

    # no-transform: a proxy must not hold the answer back to compress it, so the page sees each piece as it comes
    return StreamingResponse(gen(), media_type="text/plain; charset=utf-8", headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"})


# ---------------------------------------------------------------- the AI connection, for administrators
def admin_user(user=Depends(current_user)):
    if user.role != "admin":
        fail(403, "no_permission")
    return user


def ai_usage(db, since) -> dict:
    row = db.execute(select(func.count(), func.coalesce(func.sum(AIRequest.ok), 0), func.coalesce(func.sum(AIRequest.input_tokens), 0),
                            func.coalesce(func.sum(AIRequest.output_tokens), 0), func.coalesce(func.sum(AIRequest.web_searches), 0),
                            func.count(func.distinct(AIRequest.user_id))).where(AIRequest.at_ts >= since)).one()
    errors = db.execute(select(AIRequest.error, func.count()).where(AIRequest.at_ts >= since, AIRequest.error.is_not(None))
                        .group_by(AIRequest.error)).all()
    purposes = db.execute(select(AIRequest.purpose, func.count()).where(AIRequest.at_ts >= since).group_by(AIRequest.purpose)).all()
    return {"requests": int(row[0]), "ok": int(row[1]), "inputTokens": int(row[2]), "outputTokens": int(row[3]), "webSearches": int(row[4]),
            "accounts": int(row[5]), "errors": {k: int(n) for k, n in errors if k}, "purposes": {k: int(n) for k, n in purposes}}


@app.get("/api/admin/ai")
def ai_status(admin=Depends(admin_user), db=Depends(get_db)):
    """Whether the server's AI key is set and working, web search, usage and limits. The key itself is never sent."""
    now = int(time.time())
    return dict(ai.status(), limits=ai_limits(db), usage={"day": ai_usage(db, now - 86400), "month": ai_usage(db, now - 30 * 86400)})


class AICheckIn(BaseModel):
    web: bool = False


@app.post("/api/admin/ai/check")
def ai_check(body: AICheckIn, admin=Depends(admin_user), db=Depends(get_db)):
    throttle("ai-check:" + admin.id, limit=12)
    result = ai.check(bool(body.web))
    audit(db, admin.id, "ai_check", {"ok": bool(result.get("ok")), "code": result.get("code"), "web": (result.get("web") or {}).get("ok")})
    return result


class LimitsIn(BaseModel):
    perUser: int = Field(ge=0, le=MAX_LIMIT)
    total: int = Field(ge=0, le=MAX_LIMIT)


@app.put("/api/admin/ai/limits")
def save_ai_limits(body: LimitsIn, admin=Depends(admin_user), db=Depends(get_db)):
    data = {"perUser": int(body.perUser), "total": int(body.total)}
    row = db.get(Document, LIMITS_PATH)
    if row:
        row.data, row.version, row.owner_id = data, (row.version or 0) + 1, admin.id
    else:
        db.add(Document(path=LIMITS_PATH, collection="sys", doc_id="ai_limits", owner_id=admin.id, data=data, version=1))
    db.commit()
    audit(db, admin.id, "ai_limits", data)
    return ai_limits(db)


# ---------------------------------------------------------------- web client
@app.get("/healthz", include_in_schema=False)
def health():
    with SessionLocal() as db:
        db.execute(select(1))
    return {"ok": True, "engine": VERSION, "database": "temporary" if settings.db_temporary else "ok"}


_page = {"mtime": None}


def _client_page():
    """The web client, read once per change, with a compressed copy: hosts without a compressing proxy (Render) send
    a fifth of the bytes, and a browser that already has the page gets 304 Not Modified."""
    path = settings.frontend_dir / "index.html"
    mtime = path.stat().st_mtime_ns
    if _page["mtime"] != mtime:
        raw = path.read_bytes()
        _page.update(mtime=mtime, raw=raw, gz=gzip.compress(raw, 9), etag='W/"%s"' % hashlib.sha256(raw).hexdigest()[:32])
    return _page


@app.get("/api/version", include_in_schema=False)
def client_version():
    """Which web client the server is serving now: an open page that sees it change (an automatic deploy) offers to
    reload. Cheap: the page is read again only when its file changes."""
    if not (settings.frontend_dir / "index.html").exists():
        return {"client": None, "engine": VERSION}
    return {"client": _client_page()["etag"], "engine": VERSION}


@app.get("/students", include_in_schema=False)
def students_portal(request: Request):
    """The students' sign-in page: the same client, which shows students only the idea page."""
    return index(request)


@app.get("/supervisor", include_in_schema=False)
@app.get("/supervisors", include_in_schema=False)
def supervisors_portal(request: Request):
    """Supervisors sign in at the main address; these addresses (the browser copy's #supervisor) open it too."""
    return index(request)


@app.get("/", include_in_schema=False)
def index(request: Request):
    if not (settings.frontend_dir / "index.html").exists():
        return JSONResponse({"detail": "The web client has not been built."}, status_code=404)
    page = _client_page()
    headers = {"Cache-Control": "no-cache", "ETag": page["etag"], "Vary": "Accept-Encoding"}
    if request.headers.get("if-none-match") == page["etag"]:
        return Response(status_code=304, headers=headers)
    if "gzip" in request.headers.get("accept-encoding", "").lower():
        return Response(page["gz"], media_type="text/html; charset=utf-8", headers=dict(headers, **{"Content-Encoding": "gzip"}))
    return Response(page["raw"], media_type="text/html; charset=utf-8", headers=headers)
