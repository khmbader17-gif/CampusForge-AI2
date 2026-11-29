"""The students' page: students who can only write and send project ideas, the review by supervisors and administrators,
and the page settings an administrator controls (accepting ideas, the message to students, who creates accounts)."""
from fastapi.testclient import TestClient

from app.core import Document, SessionLocal
from app.main import IDEAS_PER_DAY, PAGE_PATH, app, init_database

H = {"X-Requested-With": "CampusForge"}
IDEA = {"title": "Smart study-room booking", "description": "Students book quiet study rooms from their phones and see which rooms are free now."}


def reset_page():
    init_database()   # the tables exist even before the first client starts
    with SessionLocal() as db:
        row = db.get(Document, PAGE_PATH)
        if row:
            db.delete(row)
            db.commit()


def as_admin(c):
    """Signs in the administrator of the shared test database, creating it when this file runs on its own."""
    r = c.post("/api/auth/login", json={"email": "owner@uni.edu", "password": "owner pass 1"}, headers=H)
    if r.status_code != 200:
        r = c.post("/api/auth/register", json={"email": "owner@uni.edu", "password": "owner pass 1", "name": "Owner"}, headers=H)
    assert r.json()["user"]["role"] == "admin"
    return r.json()["user"]


def new_student(c, email, name="Student"):
    r = c.post("/api/auth/register", json={"email": email, "password": "student pass 9", "name": name}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()["user"]


def test_new_students_can_only_send_ideas():
    reset_page()
    with TestClient(app) as admin, TestClient(app) as st, TestClient(app) as other:
        as_admin(admin)
        me = new_student(st, "idea.one@uni.edu", "Mariam")
        assert me["role"] == "ideas" and me["status"] == "active" and st.get("/api/me").json()["role"] == "ideas"
        sid = me["id"]
        # every other part of the platform is closed to the account, on the server
        blocked = [st.get("/api/store?collection=data/users/" + sid), st.get("/api/store?collection=submissions"),
                   st.get("/api/store/doc?path=data/users/%s/prefs" % sid), st.put("/api/store/doc?path=data/users/%s/prefs" % sid, json={"data": {}}, headers=H),
                   st.delete("/api/store/doc?path=data/users/%s/prefs" % sid, headers=H), st.put("/api/store/doc?path=submissions/" + sid, json={"data": {}}, headers=H),
                   st.post("/api/engine/parse", json={"text": "measure temperature"}, headers=H), st.post("/api/engine/validate", json={"project": {}}, headers=H),
                   st.post("/api/engine/analyze", json={"project": {}}, headers=H), st.post("/api/engine/reconfigure", json={"project": {}}, headers=H),
                   st.post("/api/engine/event", json={"project": {}}, headers=H), st.post("/api/ai/json", json={"prompt": "x"}, headers=H),
                   st.get("/api/users/profiles?ids=" + sid)]
        assert [r.status_code for r in blocked] == [403] * len(blocked) and {r.json()["detail"]["code"] for r in blocked} == {"ideas_only"}
        staff_only = [st.get("/api/admin/ideas"), st.get("/api/admin/users"), st.put("/api/admin/student-page", json={"open": True}, headers=H),
                      st.patch("/api/admin/ideas/x", json={"status": "accepted"}, headers=H), st.post("/api/admin/users/%s/password" % sid, json={"password": "x" * 9}, headers=H)]
        assert [r.status_code for r in staff_only] == [403] * len(staff_only)
        # what the student can do: read the page, send an idea, see their own ideas, change their password
        assert st.get("/api/ideas/page").json() == {"open": True, "message": ""}
        assert st.post("/api/ideas", json={"title": "ab", "description": IDEA["description"]}, headers=H).json()["detail"]["code"] == "bad_title"
        assert st.post("/api/ideas", json={"title": IDEA["title"], "description": "too short"}, headers=H).json()["detail"]["code"] == "bad_description"
        assert st.post("/api/ideas", json=IDEA).status_code == 403   # no CSRF header
        r = st.post("/api/ideas", json={"title": "  Smart   study-room\tbooking ", "description": IDEA["description"] + "\r\nSecond line.\x00"}, headers=H)
        assert r.status_code == 200
        idea = r.json()
        assert idea["title"] == IDEA["title"] and idea["description"].endswith("now.\nSecond line.") and idea["status"] == "new" and idea["reply"] == ""
        assert "author" not in idea and [i["id"] for i in st.get("/api/ideas/mine").json()["ideas"]] == [idea["id"]]
        assert st.post("/api/auth/password", json={"current": "student pass 9", "new": "student pass 10"}, headers=H).status_code == 200
        # another student sees only their own ideas
        new_student(other, "idea.two@uni.edu", "Salim")
        assert other.get("/api/ideas/mine").json()["ideas"] == []
        # the administrator sees the idea with its author
        got = next(i for i in admin.get("/api/admin/ideas").json()["ideas"] if i["id"] == idea["id"])
        assert got["author"]["name"] == "Mariam" and got["author"]["email"] == "idea.one@uni.edu" and got["author"]["role"] == "ideas"


def test_review_reply_and_delete():
    reset_page()
    with TestClient(app) as admin, TestClient(app) as st, TestClient(app) as sup:
        as_admin(admin)
        new_student(st, "idea.review@uni.edu", "Huda")
        idea = st.post("/api/ideas", json=IDEA, headers=H).json()
        assert admin.patch("/api/admin/ideas/" + idea["id"], json={"status": "maybe"}, headers=H).json()["detail"]["code"] == "bad_status"
        assert admin.patch("/api/admin/ideas/nope", json={"status": "accepted"}, headers=H).status_code == 404
        r = admin.patch("/api/admin/ideas/" + idea["id"], json={"status": "changes", "reply": "Add who will use it and what it costs."}, headers=H).json()
        assert r["status"] == "changes" and r["reviewedAt"] and r["author"]["name"] == "Huda"
        mine = st.get("/api/ideas/mine").json()["ideas"][0]
        assert mine["status"] == "changes" and mine["reply"] == "Add who will use it and what it costs." and mine["reviewedAt"]
        # a supervisor reviews too, but neither deletes ideas nor changes the page
        admin.post("/api/admin/users", json={"email": "sup@uni.edu", "name": "Supervisor", "password": "super pass 1", "role": "supervisor"}, headers=H)
        assert sup.post("/api/auth/login", json={"email": "sup@uni.edu", "password": "super pass 1"}, headers=H).status_code == 200
        assert any(i["id"] == idea["id"] for i in sup.get("/api/admin/ideas").json()["ideas"])
        assert sup.patch("/api/admin/ideas/" + idea["id"], json={"status": "accepted"}, headers=H).json()["status"] == "accepted"
        assert sup.delete("/api/admin/ideas/" + idea["id"], headers=H).status_code == 403
        assert sup.put("/api/admin/student-page", json={"open": False}, headers=H).status_code == 403
        assert st.get("/api/ideas/mine").json()["ideas"][0]["status"] == "accepted"
        assert admin.delete("/api/admin/ideas/" + idea["id"], headers=H).status_code == 200
        assert st.get("/api/ideas/mine").json()["ideas"] == []


def test_page_settings_and_who_creates_accounts():
    reset_page()
    try:
        with TestClient(app) as admin, TestClient(app) as st, TestClient(app) as c:
            as_admin(admin)
            new_student(st, "idea.page@uni.edu")
            assert admin.put("/api/admin/student-page", json={"open": True, "signup": "maybe"}, headers=H).json()["detail"]["code"] == "bad_signup"
            page = admin.put("/api/admin/student-page", json={"open": False, "message": "Send your idea before the 30th.\r\nOne idea each.", "signup": "approve"}, headers=H).json()
            assert page == {"open": False, "message": "Send your idea before the 30th.\nOne idea each.", "signup": "approve", "newRole": "ideas", "saved": True}
            assert st.get("/api/ideas/page").json() == {"open": False, "message": "Send your idea before the 30th.\nOne idea each."}
            assert st.post("/api/ideas", json=IDEA, headers=H).json()["detail"]["code"] == "ideas_closed"
            cfg = c.get("/api/config").json()
            assert cfg["allowSignup"] is True and cfg["autoApprove"] is False
            assert c.post("/api/auth/register", json={"email": "wait@uni.edu", "password": "password 123", "name": "W"}, headers=H).json() == {"pending": True}
            assert c.post("/api/auth/login", json={"email": "wait@uni.edu", "password": "password 123"}, headers=H).json()["detail"]["code"] == "pending"
            admin.put("/api/admin/student-page", json={"open": True, "message": "", "signup": "closed"}, headers=H)
            assert c.get("/api/config").json()["allowSignup"] is False
            assert c.post("/api/auth/register", json={"email": "late@uni.edu", "password": "password 123", "name": "L"}, headers=H).json()["detail"]["code"] == "signup_closed"
            admin.put("/api/admin/student-page", json={"open": True, "message": "", "signup": "open"}, headers=H)
            assert c.post("/api/auth/register", json={"email": "late@uni.edu", "password": "password 123", "name": "L"}, headers=H).json()["user"]["role"] == "ideas"
            assert st.post("/api/ideas", json=IDEA, headers=H).status_code == 200
            assert admin.get("/api/admin/ideas").json()["page"]["signup"] == "open"
    finally:
        reset_page()


def test_daily_limit():
    reset_page()
    with TestClient(app) as st:
        new_student(st, "idea.many@uni.edu")
        for n in range(IDEAS_PER_DAY):
            assert st.post("/api/ideas", json=dict(IDEA, title="Idea number %d" % n), headers=H).status_code == 200
        assert st.post("/api/ideas", json=IDEA, headers=H).json()["detail"]["code"] == "too_many_ideas"
        assert len(st.get("/api/ideas/mine").json()["ideas"]) == IDEAS_PER_DAY


def test_accounts_created_by_the_administrator_and_password_reset():
    reset_page()
    with TestClient(app) as admin, TestClient(app) as st, TestClient(app) as st2:
        as_admin(admin)
        u = admin.post("/api/admin/users", json={"email": "given@uni.edu", "name": "Given", "password": "temporary 1"}, headers=H).json()
        assert u["role"] == "ideas" and u["status"] == "active"
        assert admin.post("/api/admin/users", json={"email": "x@uni.edu", "name": "X", "password": "temporary 1", "role": "owner"}, headers=H).json()["detail"]["code"] == "bad_role"
        assert st.post("/api/auth/login", json={"email": "given@uni.edu", "password": "temporary 1"}, headers=H).status_code == 200
        assert admin.post("/api/admin/users/%s/password" % u["id"], json={"password": "brand new 2"}, headers=H).json() == {"ok": True}
        assert admin.post("/api/admin/users/nope/password", json={"password": "brand new 2"}, headers=H).status_code == 404
        assert st.get("/api/me").status_code == 401   # the old session ended
        assert st2.post("/api/auth/login", json={"email": "given@uni.edu", "password": "temporary 1"}, headers=H).status_code == 401
        assert st2.post("/api/auth/login", json={"email": "given@uni.edu", "password": "brand new 2"}, headers=H).status_code == 200
        assert admin.patch("/api/admin/users/" + u["id"], json={"role": "owner"}, headers=H).json()["detail"]["code"] == "bad_role"
        # opening the whole platform to the account
        assert admin.patch("/api/admin/users/" + u["id"], json={"role": "student"}, headers=H).json()["role"] == "student"
        assert st2.get("/api/store?collection=data/users/" + u["id"]).status_code == 200
        assert st2.post("/api/ideas", json=IDEA, headers=H).status_code == 200   # full-platform students may send ideas too


def test_students_address_serves_the_client():
    with TestClient(app) as c:
        r = c.get("/students")
        assert r.status_code == 200 and "CampusForge AI" in r.text and r.headers["cache-control"] == "no-cache"


def test_a_fair_on_one_network():
    """Judges at a fair sign up on their own phones over the venue's Wi-Fi, so the server sees one address for all of them:
    thirty of them sign up and send an idea, and every idea reaches the administrator; the limit per address still exists."""
    from app.main import _attempts
    reset_page()
    _attempts.clear()
    try:
        with TestClient(app) as admin:
            as_admin(admin)
            _attempts.clear()   # the administrator's own sign-in above does not count towards the judges
            for n in range(30):
                with TestClient(app) as judge:
                    new_student(judge, "judge%d@fair.example" % n, "Judge %d" % n)
                    r = judge.post("/api/ideas", json={"title": "Idea of judge %d" % n, "description": IDEA["description"]}, headers=H)
                    assert r.status_code == 200, r.text
            titles = {i["title"] for i in admin.get("/api/admin/ideas", headers=H).json()["ideas"]}
            assert all("Idea of judge %d" % n in titles for n in range(30))
            with TestClient(app) as late:
                codes = [late.post("/api/auth/register", json={"email": "late%d@fair.example" % n, "password": "judge pass 9", "name": "Late"}, headers=H).status_code
                         for n in range(31)]
            assert codes[:30] == [200] * 30 and codes[30] == 429, codes
    finally:
        _attempts.clear()
