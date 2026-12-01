"""Supervisors and their permissions: an administrator adds supervisors and chooses what each one can use; the server
opens to a supervisor only the parts of the platform they were given, and a change applies to their next request."""
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text

from app import ai
from app.core import (PERMISSIONS, STUDENT_PERMISSIONS, SUPERVISOR_DEFAULT, Document, SessionLocal, User, add_missing_columns,
                      clean_permissions, permissions_of, settings)
from app.main import _attempts, app, init_database

H = {"X-Requested-With": "CampusForge"}
IDEA = {"title": "Quiet rooms on the map", "description": "A campus map that shows which study rooms are quiet right now, from simple noise sensors."}


def as_admin(c):
    init_database()
    _attempts.clear()   # the whole suite signs the same administrator in more often than the sign-in limit allows
    r = c.post("/api/auth/login", json={"email": "owner@uni.edu", "password": "owner pass 1"}, headers=H)
    if r.status_code != 200:
        r = c.post("/api/auth/register", json={"email": "owner@uni.edu", "password": "owner pass 1", "name": "Owner"}, headers=H)
    assert r.json()["user"]["role"] == "admin"
    return r.json()["user"]


def unique(name):
    return "%s.%s@uni.edu" % (name, uuid.uuid4().hex[:8])


def add_supervisor(admin, sup, permissions=None, name="Supervisor"):
    """The administrator adds a supervisor (with the given permissions, or the default set) and the supervisor signs in."""
    email, body = unique("sup"), {"name": name, "password": "super pass 1", "role": "supervisor"}
    body["email"] = email
    if permissions is not None:
        body["permissions"] = permissions
    r = admin.post("/api/admin/users", json=body, headers=H)
    assert r.status_code == 200, r.text
    assert sup.post("/api/auth/login", json={"email": email, "password": "super pass 1"}, headers=H).status_code == 200
    return r.json()


def set_permissions(admin, uid, permissions):
    r = admin.patch("/api/admin/users/" + uid, json={"permissions": permissions}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()["permissions"]


def new_idea_student(c):
    r = c.post("/api/auth/register", json={"email": unique("idea"), "password": "student pass 9", "name": "Ideas student"}, headers=H)
    assert r.status_code == 200 and r.json()["user"]["role"] == "ideas", r.text
    return r.json()["user"]


def project_doc():
    return {"id": "px", "title": {"en": "Room sensors", "ar": "حساسات القاعات"}, "functions": [], "components": [], "current": {"config": {"assign": {}, "aux": []}, "overrides": {}}}


def test_the_permission_catalogue():
    assert clean_permissions(["ideas_delete", "ai", "nope", "ai"]) == ["projects", "ai", "ideas_view", "ideas_delete"]
    assert clean_permissions(None) == [] and clean_permissions([]) == []
    assert set(SUPERVISOR_DEFAULT) <= set(PERMISSIONS) and set(STUDENT_PERMISSIONS) <= set(PERMISSIONS)
    assert permissions_of(User(role="admin")) == list(PERMISSIONS)
    assert permissions_of(User(role="supervisor", permissions=None)) == list(SUPERVISOR_DEFAULT)
    assert permissions_of(User(role="supervisor", permissions=["catalog"])) == ["catalog"]
    assert permissions_of(User(role="student", permissions=["catalog"])) == list(STUDENT_PERMISSIONS)
    assert permissions_of(User(role="ideas")) == []
    with TestClient(app) as admin, TestClient(app) as sup, TestClient(app) as sup2:
        me = as_admin(admin)
        assert admin.get("/api/me").json()["permissions"] == list(PERMISSIONS) and me["permissions"] == list(PERMISSIONS)
        made = add_supervisor(admin, sup, ["ideas_delete", "discover"])
        assert made["role"] == "supervisor" and made["permissions"] == ["projects", "discover", "ideas_view", "ideas_delete"]
        assert sup.get("/api/me").json()["permissions"] == made["permissions"]
        assert add_supervisor(admin, sup2)["permissions"] == list(SUPERVISOR_DEFAULT)   # no choice saved yet: the default set
        bad = admin.post("/api/admin/users", json={"email": unique("bad"), "name": "B", "password": "super pass 1", "role": "supervisor", "permissions": ["root"]}, headers=H)
        assert bad.status_code == 400 and bad.json()["detail"]["code"] == "bad_permission"
        st = admin.post("/api/admin/users", json={"email": unique("st"), "name": "S", "password": "super pass 1", "role": "student", "permissions": ["catalog"]}, headers=H)
        assert st.json()["detail"]["code"] == "not_supervisor"
        assert admin.patch("/api/admin/users/" + me["id"], json={"permissions": ["catalog"]}, headers=H).json()["detail"]["code"] == "not_supervisor"
        assert admin.patch("/api/admin/users/" + made["id"], json={"permissions": ["x"]}, headers=H).json()["detail"]["code"] == "bad_permission"


def test_a_supervisor_without_permissions_reaches_nothing(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "test-key")
    monkeypatch.setattr(ai, "stream_answer", lambda prompt, tier, purpose, on_usage, images=None, **kw: iter(['{"ok": true}']))
    with TestClient(app) as admin, TestClient(app) as sup, TestClient(app) as st:
        as_admin(admin)
        student = new_idea_student(st)
        idea = st.post("/api/ideas", json=IDEA, headers=H).json()
        s = add_supervisor(admin, sup, [])
        assert s["permissions"] == [] and sup.get("/api/me").json()["permissions"] == []
        uid = s["id"]
        closed = [sup.get("/api/admin/ideas"), sup.patch("/api/admin/ideas/" + idea["id"], json={"status": "accepted"}, headers=H),
                  sup.delete("/api/admin/ideas/" + idea["id"], headers=H), sup.put("/api/admin/student-page", json={"open": False}, headers=H),
                  sup.get("/api/admin/users"), sup.post("/api/admin/users", json={"email": unique("n"), "name": "N", "password": "temporary 1"}, headers=H),
                  sup.patch("/api/admin/users/" + student["id"], json={"status": "suspended"}, headers=H),
                  sup.post("/api/admin/users/%s/password" % student["id"], json={"password": "temporary 2"}, headers=H),
                  sup.post("/api/engine/parse", json={"text": "measure noise"}, headers=H), sup.post("/api/engine/validate", json={"project": {}}, headers=H)]
        closed += [sup.post("/api/ai/json", json={"prompt": "x", "purpose": p}, headers=H) for p in ("discovery", "novelty", "sustain", "inspire", "parts", "extract", "generic")]
        assert [r.status_code for r in closed] == [403] * len(closed)
        assert {r.json()["detail"]["code"] for r in closed} == {"no_permission"}
        assert sup.put("/api/store/doc?path=data/users/%s/p_px" % uid, json={"data": project_doc()}, headers=H).status_code == 403
        # their own settings still save, students' submitted projects and names stay private, the shared catalog stays read-only
        assert sup.put("/api/store/doc?path=data/users/%s/prefs" % uid, json={"data": {"weights": {}}}, headers=H).status_code == 200
        assert [d["id"] for d in sup.get("/api/store?collection=submissions").json()["docs"]] == []
        assert sup.get("/api/users/profiles?ids=" + student["id"]).json()["profiles"] == {}
        cat = sup.get("/api/store/doc?path=data/users/%s/catalog" % uid).json()["data"]
        cat["items"] = cat["items"][:3]
        assert sup.put("/api/store/doc?path=org/catalog", json={"data": cat}, headers=H).status_code == 403
        assert sup.put("/api/store/doc?path=data/users/%s/catalog" % uid, json={"data": cat}, headers=H).status_code == 200   # a private copy
        with SessionLocal() as db:
            assert len(db.get(Document, "org/catalog").data["items"]) > 3
            assert db.get(Document, "data/users/%s/catalog" % uid) is not None


def test_each_permission_opens_its_own_part(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "test-key")
    monkeypatch.setattr(ai, "stream_answer", lambda prompt, tier, purpose, on_usage, images=None, **kw: iter(['{"ok": true}']))
    with TestClient(app) as admin, TestClient(app) as sup, TestClient(app) as st, TestClient(app) as full:
        as_admin(admin)
        student = new_idea_student(st)
        idea = st.post("/api/ideas", json=IDEA, headers=H).json()
        uid = add_supervisor(admin, sup, [])["id"]
        # projects: the FGAR engine and project documents
        assert set_permissions(admin, uid, ["projects"]) == ["projects"]
        assert sup.post("/api/engine/parse", json={"text": "measure noise in a room"}, headers=H).status_code == 200
        assert sup.put("/api/store/doc?path=data/users/%s/p_px" % uid, json={"data": project_doc()}, headers=H).status_code == 200
        assert sup.post("/api/ai/json", json={"prompt": "x", "purpose": "extract"}, headers=H).status_code == 403
        # ai: help inside projects; discover: worldwide discovery and new features; sustain: the Sustainability Studio
        expect = {"ai": {"parts", "extract", "generic"}, "discover": {"discovery", "novelty"}, "sustain": {"sustain", "inspire"}}
        for perm, purposes in expect.items():
            set_permissions(admin, uid, [perm])
            for p in ("discovery", "novelty", "sustain", "inspire", "parts", "extract", "generic"):
                r = sup.post("/api/ai/json", json={"prompt": "x", "purpose": p}, headers=H)
                assert r.status_code == (200 if p in purposes else 403), (perm, p, r.status_code)
        # ideas: seeing, reviewing and deleting are separate permissions
        set_permissions(admin, uid, ["ideas_view"])
        assert any(i["id"] == idea["id"] for i in sup.get("/api/admin/ideas").json()["ideas"])
        assert sup.patch("/api/admin/ideas/" + idea["id"], json={"status": "accepted"}, headers=H).status_code == 403
        assert set_permissions(admin, uid, ["ideas_review"]) == ["ideas_view", "ideas_review"]
        assert sup.patch("/api/admin/ideas/" + idea["id"], json={"status": "review", "reply": "Looks good."}, headers=H).json()["status"] == "review"
        assert sup.delete("/api/admin/ideas/" + idea["id"], headers=H).status_code == 403
        assert sup.put("/api/admin/student-page", json={"open": False}, headers=H).status_code == 403
        set_permissions(admin, uid, ["student_page"])
        page = sup.put("/api/admin/student-page", json={"open": True, "message": "Ideas close on Thursday.", "signup": "open"}, headers=H).json()
        assert page["message"] == "Ideas close on Thursday." and sup.get("/api/admin/ideas").status_code == 403
        set_permissions(admin, uid, ["ideas_delete"])
        assert sup.delete("/api/admin/ideas/" + idea["id"], headers=H).status_code == 200 and st.get("/api/ideas/mine").json()["ideas"] == []
        # submissions: students' sent projects and their names
        full.post("/api/auth/register", json={"email": unique("full"), "password": "student pass 9", "name": "Full student"}, headers=H)
        fid = full.get("/api/me").json()["id"]
        admin.patch("/api/admin/users/" + fid, json={"role": "student"}, headers=H)
        assert full.put("/api/store/doc?path=submissions/" + fid, json={"data": {"projects": {}}}, headers=H).status_code == 200
        assert sup.get("/api/store/doc?path=submissions/" + fid).status_code == 403
        set_permissions(admin, uid, ["submissions"])
        assert fid in [d["id"] for d in sup.get("/api/store?collection=submissions").json()["docs"]]
        assert sup.get("/api/store/doc?path=submissions/" + fid).json()["exists"] is True
        assert sup.get("/api/users/profiles?ids=" + fid).json()["profiles"][fid]["name"] == "Full student"
        assert student["id"]


def test_managing_students_reaches_student_accounts_only():
    with TestClient(app) as admin, TestClient(app) as sup, TestClient(app) as other, TestClient(app) as st, TestClient(app) as st2:
        owner = as_admin(admin)
        sid = add_supervisor(admin, sup, ["students"])["id"]
        oid = add_supervisor(admin, other, ["ideas_view"], name="Other supervisor")["id"]
        student = new_idea_student(st)
        listed = sup.get("/api/admin/users").json()["users"]
        assert listed and {u["role"] for u in listed} <= {"ideas", "student"} and student["id"] in [u["id"] for u in listed]
        assert not {owner["id"], sid, oid} & {u["id"] for u in listed}
        # creating accounts: students only
        made = sup.post("/api/admin/users", json={"email": unique("made"), "name": "Made", "password": "temporary 1"}, headers=H).json()
        assert made["role"] == "ideas" and made["permissions"] == []
        for role in ("supervisor", "admin"):
            r = sup.post("/api/admin/users", json={"email": unique("x"), "name": "X", "password": "temporary 1", "role": role}, headers=H)
            assert r.status_code == 403 and r.json()["detail"]["code"] == "no_permission"
        assert sup.post("/api/admin/users", json={"email": unique("x"), "name": "X", "password": "temporary 1", "role": "student"}, headers=H).json()["role"] == "student"
        # changing student accounts: open the platform, suspend, approve; never make staff or touch staff
        assert sup.patch("/api/admin/users/" + student["id"], json={"role": "student"}, headers=H).json()["role"] == "student"
        assert sup.patch("/api/admin/users/" + student["id"], json={"role": "supervisor"}, headers=H).status_code == 403
        assert sup.patch("/api/admin/users/" + made["id"], json={"permissions": []}, headers=H).status_code == 403
        assert sup.patch("/api/admin/users/" + made["id"], json={"status": "suspended"}, headers=H).json()["status"] == "suspended"
        assert sup.patch("/api/admin/users/" + made["id"], json={"status": "active"}, headers=H).json()["status"] == "active"
        for target in (owner["id"], oid, sid):
            assert sup.patch("/api/admin/users/" + target, json={"status": "suspended"}, headers=H).status_code == 403
            assert sup.post("/api/admin/users/%s/password" % target, json={"password": "taken over 1"}, headers=H).status_code == 403
        # a new password for a student ends the student's sessions
        assert sup.post("/api/admin/users/%s/password" % student["id"], json={"password": "brand new 22"}, headers=H).json() == {"ok": True}
        assert st.get("/api/me").status_code == 401
        assert st2.post("/api/auth/login", json={"email": student["email"], "password": "brand new 22"}, headers=H).status_code == 200
        assert admin.get("/api/me").status_code == 200 and other.get("/api/me").status_code == 200


def test_catalog_managers_edit_the_shared_catalog():
    with TestClient(app) as admin, TestClient(app) as sup, TestClient(app) as full:
        as_admin(admin)
        uid = add_supervisor(admin, sup, ["catalog"])["id"]
        full.post("/api/auth/register", json={"email": unique("cat"), "password": "student pass 9", "name": "Catalog reader"}, headers=H)
        fid = full.get("/api/me").json()["id"]
        admin.patch("/api/admin/users/" + fid, json={"role": "student"}, headers=H)
        docs = {d["id"]: d["data"] for d in sup.get("/api/store?collection=data/users/" + uid).json()["docs"]}
        cat = docs["catalog"]
        part = {"id": "R-STAFF-1", "name": "Noise sensor board", "category": "sensor", "provides": {"sound_sensing": []}, "requires": [], "cost": 2, "leadDays": 3,
                "effortDays": 1, "confidence": 0.8, "status": "AVAILABLE", "verified": True}
        cat["items"].append(part)
        assert sup.put("/api/store/doc?path=data/users/%s/catalog" % uid, json={"data": cat}, headers=H).status_code == 200
        cats = docs["categories"]
        cats["items"].append({"id": "cat-staff", "en": "Lab kits", "ar": "حقائب المختبر"})
        assert sup.put("/api/store/doc?path=data/users/%s/categories" % uid, json={"data": cats}, headers=H).status_code == 200
        with SessionLocal() as db:
            assert db.get(Document, "data/users/%s/catalog" % uid) is None   # written to the shared catalog, not a copy
            assert any(r["id"] == "R-STAFF-1" for r in db.get(Document, "org/catalog").data["items"])
            assert any(c["id"] == "cat-staff" for c in db.get(Document, "org/categories").data["items"])
        # everyone sees the change: the administrator and full-platform students
        assert any(r["id"] == "R-STAFF-1" for r in admin.get("/api/store/doc?path=org/catalog").json()["data"]["items"])
        seen = {d["id"]: d["data"] for d in full.get("/api/store?collection=data/users/" + fid).json()["docs"]}
        assert any(r["id"] == "R-STAFF-1" for r in seen["catalog"]["items"])
        assert sup.put("/api/store/doc?path=org/student_page", json={"data": {"open": False}}, headers=H).status_code == 403
        # put back the shared catalog for the other tests
        cat["items"] = [r for r in cat["items"] if r["id"] != "R-STAFF-1"]
        cats["items"] = [c for c in cats["items"] if c["id"] != "cat-staff"]
        assert admin.put("/api/store/doc?path=org/catalog", json={"data": cat}, headers=H).status_code == 200
        assert admin.put("/api/store/doc?path=org/categories", json={"data": cats}, headers=H).status_code == 200


def test_changes_apply_to_the_next_request():
    with TestClient(app) as admin, TestClient(app) as sup:
        as_admin(admin)
        s = add_supervisor(admin, sup, ["ideas_view"])
        assert sup.get("/api/admin/ideas").status_code == 200
        set_permissions(admin, s["id"], [])
        assert sup.get("/api/admin/ideas").status_code == 403 and sup.get("/api/me").json()["permissions"] == []
        # back to a student: the permissions go; a supervisor again: the default set until the next choice
        assert admin.patch("/api/admin/users/" + s["id"], json={"role": "student"}, headers=H).json()["permissions"] == list(STUDENT_PERMISSIONS)
        assert admin.patch("/api/admin/users/" + s["id"], json={"role": "supervisor"}, headers=H).json()["permissions"] == list(SUPERVISOR_DEFAULT)
        assert admin.patch("/api/admin/users/" + s["id"], json={"role": "supervisor", "permissions": ["catalog"]}, headers=H).json()["permissions"] == ["catalog"]
        # suspending ends the supervisor's sessions
        assert admin.patch("/api/admin/users/" + s["id"], json={"status": "suspended"}, headers=H).json()["status"] == "suspended"
        assert sup.get("/api/me").status_code == 401


def test_an_older_database_gains_the_permissions_column(tmp_path):
    eng = create_engine("sqlite:///" + str(tmp_path / "old.db"))
    with eng.begin() as conn:
        conn.execute(text("CREATE TABLE users (id VARCHAR(36) PRIMARY KEY, email VARCHAR(255), name VARCHAR(120), password_hash VARCHAR(255), role VARCHAR(20), "
                          "status VARCHAR(20), institution VARCHAR(160), country VARCHAR(2), created_at DATETIME, last_login DATETIME)"))
        conn.execute(text("INSERT INTO users (id, email, name, password_hash, role, status, institution, country) VALUES ('u1', 's@uni.edu', 'S', 'x', 'supervisor', 'active', '', '')"))
    add_missing_columns(eng)
    add_missing_columns(eng)   # a second start changes nothing
    assert "permissions" in {c["name"] for c in inspect(eng).get_columns("users")}
    with eng.connect() as conn:
        assert conn.execute(text("SELECT permissions FROM users WHERE id = 'u1'")).scalar() is None
    assert permissions_of(User(role="supervisor", permissions=None)) == list(SUPERVISOR_DEFAULT)
