"""End-to-end API flows: accounts, private workspaces, submissions, engine endpoints and Claude streaming."""
from fastapi.testclient import TestClient

from app import ai
from app.core import SEED, settings
from app.fgar.engine import Context, close_requirements
from app.main import app

H = {"X-Requested-With": "CampusForge"}


def sample_project():
    p = {k: v for k, v in SEED["PROJECTS"][0].items() if k != "baseline"}
    ctx = Context(SEED["CATALOG"], owned=p["owned"])
    aux = close_requirements(p, SEED["PROJECTS"][0]["baseline"], ctx, limit=1)["closures"][0]
    cfg = {"assign": dict(SEED["PROJECTS"][0]["baseline"]), "aux": aux}
    p["original"] = {"config": cfg, "overrides": {}}
    p["current"] = {"config": cfg, "overrides": {}}
    return p


def test_full_flow():
    with TestClient(app) as owner, TestClient(app) as student:
        r = owner.post("/api/auth/register", json={"email": "owner@uni.edu", "password": "owner pass 1", "name": "Owner"}, headers=H)
        assert r.status_code == 200 and r.json()["user"]["role"] == "admin"
        r = student.post("/api/auth/register", json={"email": "student@uni.edu", "password": "student pass 2", "name": "Student"}, headers=H)
        assert r.json()["user"]["role"] == "ideas"   # a new student only writes and sends ideas until an administrator opens the platform
        sid, aid = student.get("/api/me").json()["id"], owner.get("/api/me").json()["id"]
        assert student.get("/api/store?collection=data/users/%s" % sid).json()["detail"]["code"] == "ideas_only"
        assert owner.patch("/api/admin/users/" + sid, json={"role": "student"}, headers=H).json()["role"] == "student"
        assert student.put("/api/store/doc?path=data/users/%s/prefs" % sid, json={"data": {}}).status_code == 403  # no CSRF header
        assert student.put("/api/store/doc?path=data/users/%s/prefs" % sid, json={"data": {"x": 1}}, headers=H).status_code == 200
        assert owner.get("/api/store/doc?path=data/users/%s/prefs" % sid).status_code == 403
        ids = [d["id"] for d in student.get("/api/store?collection=data/users/%s" % sid).json()["docs"]]
        assert "catalog" in ids and "prefs" in ids
        cat = owner.get("/api/store/doc?path=data/users/%s/catalog" % aid).json()["data"]
        assert len(cat["items"]) == len(SEED["CATALOG"])
        cat["items"].append({"id": "R-LAB-1", "name": "Lab sensor", "category": "sensor", "provides": {"temp_sensing": []}, "requires": ["gpio"], "cost": 0, "leadDays": 0,
                             "effortDays": 1, "confidence": 0.9, "status": "AVAILABLE", "verified": True})
        assert owner.put("/api/store/doc?path=data/users/%s/catalog" % aid, json={"data": cat}, headers=H).status_code == 200
        docs = {d["id"]: d["data"] for d in student.get("/api/store?collection=data/users/%s" % sid).json()["docs"]}
        assert len(docs["catalog"]["items"]) == len(SEED["CATALOG"]) + 1
        assert student.put("/api/store/doc?path=data/users/%s/catalog" % aid, json={"data": cat}, headers=H).status_code == 403
        p = sample_project()
        sub = {"projects": {p["id"]: {"title": p["title"], "submittedAt": 1, "project": p}}}
        assert student.put("/api/store/doc?path=submissions/%s" % sid, json={"data": sub}, headers=H).status_code == 200
        assert student.put("/api/store/doc?path=submissions/%s" % aid, json={"data": sub}, headers=H).status_code == 403
        all_subs = owner.get("/api/store?collection=submissions").json()["docs"]
        assert len(all_subs) == 1 and all_subs[0]["data"]["projects"][p["id"]]["serverCheck"]["valid"] is True
        assert [d["id"] for d in student.get("/api/store?collection=submissions").json()["docs"]] == [sid]
        assert owner.get("/api/users/profiles?ids=" + sid).json()["profiles"][sid]["name"] == "Student"
        assert student.get("/api/users/profiles?ids=" + aid).json()["profiles"] == {}
        ev = student.post("/api/engine/event", json={"project": p, "changes": [{"res": "R-ESP32", "to": "UNAVAILABLE"}]}, headers=H).json()
        assert ev["identical"] and ev["result"]["evaluated"] < ev["result"]["total"]
        p2 = sample_project()
        p2["current"]["overrides"] = {"R-ESP32": "UNAVAILABLE"}
        rc = student.post("/api/engine/reconfigure", json={"project": p2, "top": 3}, headers=H).json()
        assert rc["validCount"] > 0 and {c["to"] for c in rc["valid"][0]["metrics"]["changes"]} == {"R-PICOW"}
        assert student.post("/api/engine/validate", json={"project": p}, headers=H).json()["valid"] is True
        assert student.post("/api/engine/parse", json={"text": "measure temperature and humidity, send over wifi, dashboard, budget 40 OMR, 8 weeks"}, headers=H).json()["constraints"] == {"budget": 40.0, "deadlineDays": 56}
        assert student.post("/api/ai/json", json={"prompt": "x"}, headers=H).json()["detail"]["code"] == "sampling_disabled"
        assert owner.get("/api/admin/users").status_code == 200 and student.get("/api/admin/users").status_code == 403
        assert owner.patch("/api/admin/users/" + aid, json={"role": "student"}, headers=H).json()["detail"]["code"] == "last_admin"
        assert owner.patch("/api/admin/users/" + sid, json={"role": "supervisor"}, headers=H).status_code == 200
        assert len(student.get("/api/store?collection=submissions").json()["docs"]) == 1
        assert student.post("/api/auth/logout", headers=H).status_code == 200 and student.get("/api/me").status_code == 401


def test_domains_and_approval():
    settings.allowed_domains, settings.auto_approve = ["uni.edu"], False
    try:
        with TestClient(app) as c, TestClient(app) as admin:
            assert c.post("/api/auth/register", json={"email": "x@gmail.com", "password": "password 123", "name": "X"}, headers=H).json()["detail"]["code"] == "domain_not_allowed"
            assert c.post("/api/auth/register", json={"email": "new@dept.uni.edu", "password": "password 123", "name": "New"}, headers=H).json() == {"pending": True}
            assert c.post("/api/auth/login", json={"email": "new@dept.uni.edu", "password": "password 123"}, headers=H).json()["detail"]["code"] == "pending"
            admin.post("/api/auth/login", json={"email": "owner@uni.edu", "password": "owner pass 1"}, headers=H)
            uid = next(u["id"] for u in admin.get("/api/admin/users").json()["users"] if u["email"] == "new@dept.uni.edu")
            admin.patch("/api/admin/users/" + uid, json={"status": "active"}, headers=H)
            assert c.post("/api/auth/login", json={"email": "new@dept.uni.edu", "password": "password 123"}, headers=H).status_code == 200
    finally:
        settings.allowed_domains, settings.auto_approve = [], True


def test_claude_streaming(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "test-key")
    calls = {}

    def fake(prompt, tier, purpose, on_usage, images=None, **kw):
        calls["purpose"], calls["prompt"] = purpose, ai.adapt_prompt(prompt, purpose)
        yield '{"items": ['
        yield '{"title": "A"}]}'

    monkeypatch.setattr(ai, "stream_answer", fake)
    with TestClient(app) as c:
        c.post("/api/auth/login", json={"email": "owner@uni.edu", "password": "owner pass 1"}, headers=H)
        prompt = "Using only your own knowledge (you have no web access in this task), list real work."
        r = c.post("/api/ai/json", json={"prompt": prompt, "purpose": "discovery"}, headers=H)
        assert r.status_code == 200 and r.text == '{"items": [{"title": "A"}]}'
        assert calls["purpose"] == "discovery" and calls["prompt"].startswith("Using the web search tool") and '"url"' in calls["prompt"]

        def broken(prompt, tier, purpose, on_usage, images=None, **kw):
            yield "partial"
            raise RuntimeError("boom")

        monkeypatch.setattr(ai, "stream_answer", broken)
        assert c.post("/api/ai/json", json={"prompt": "x"}, headers=H).text == "partial\u0000CF-ERROR:failed"


PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="


def test_claude_images(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "test-key")
    seen = {}

    def fake(prompt, tier, purpose, on_usage, images=None, **kw):
        seen["purpose"], seen["images"] = purpose, images
        yield "{}"

    monkeypatch.setattr(ai, "stream_answer", fake)
    with TestClient(app) as c:
        c.post("/api/auth/login", json={"email": "owner@uni.edu", "password": "owner pass 1"}, headers=H)
        body = {"prompt": "You are the Sustainability Studio of CampusForge AI.", "purpose": "sustain", "images": [{"media_type": "image/png", "data": PNG}]}
        assert c.post("/api/ai/json", json=body, headers=H).status_code == 200
        assert seen["purpose"] == "sustain" and seen["images"] == [{"media_type": "image/png", "data": PNG}]
        bad = dict(body, images=[{"media_type": "image/png", "data": "not base64!"}])
        r = c.post("/api/ai/json", json=bad, headers=H)
        assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_image"
        assert c.post("/api/ai/json", json=dict(body, images=[{"media_type": "image/svg+xml", "data": PNG}]), headers=H).status_code == 422
        assert c.post("/api/ai/json", json=dict(body, images=[{"media_type": "image/png", "data": PNG}] * 7), headers=H).status_code == 422


def test_images_reach_claude_as_content_blocks(monkeypatch):
    import types
    calls = []

    class Stream:
        def __init__(self, kw):
            calls.append(kw)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        text_stream = iter(["{}"])

        def get_final_message(self):
            return types.SimpleNamespace(stop_reason="end_turn", usage=None, content=[])

    class Client:
        def __init__(self, api_key=None):
            self.messages = types.SimpleNamespace(stream=lambda **kw: Stream(kw))

    monkeypatch.setattr(ai.anthropic, "Anthropic", Client)
    monkeypatch.setattr(settings, "web_search", True)
    list(ai.stream_answer("Sustainability Studio", "default", "sustain", lambda f, m: None, [{"media_type": "image/jpeg", "data": "AAAA"}]))
    content = calls[0]["messages"][0]["content"]
    assert content[0] == {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "AAAA"}}
    assert content[-1] == {"type": "text", "text": "Sustainability Studio"} and "tools" not in calls[0] and calls[0]["max_tokens"] == 8000
    list(ai.stream_answer("Inspiration finder", "default", "inspire", lambda f, m: None))
    assert calls[1]["tools"][0]["name"] == "web_search" and calls[1]["messages"][0]["content"].startswith("Inspiration finder")


def test_novelty_search_uses_the_web(monkeypatch):
    """Claude's search for a new feature runs with live web search and asks for the pages it checked."""
    calls = []

    class Stream:
        def __init__(self, kw):
            calls.append(kw)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        text_stream = iter(["{}"])

        def get_final_message(self):
            import types
            return types.SimpleNamespace(stop_reason="end_turn", usage=None, content=[])

    class Client:
        def __init__(self, api_key=None):
            import types
            self.messages = types.SimpleNamespace(stream=lambda **kw: Stream(kw))

    monkeypatch.setattr(ai.anthropic, "Anthropic", Client)
    monkeypatch.setattr(settings, "web_search", True)
    prompt = "You are the Novelty module of CampusForge AI.\nUsing only your own knowledge (no web access in this task), find 3 new features that would make the project different."
    list(ai.stream_answer(prompt, "default", "novelty", lambda f, m: None))
    sent = calls[0]["messages"][0]["content"]
    assert calls[0]["tools"][0]["name"] == "web_search" and calls[0]["max_tokens"] == 8000
    assert "Using the web search tool to find and check real sources, find 3 new features" in sent and "own knowledge" not in sent
    assert sent.endswith(ai.WEB_RULES["novelty"]) and '"sources"' in sent
    monkeypatch.setattr(settings, "web_search", False)
    list(ai.stream_answer(prompt, "default", "novelty", lambda f, m: None))
    assert "tools" not in calls[1] and calls[1]["messages"][0]["content"] == prompt


def test_novelty_purpose_is_accepted(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "test-key")
    seen = {}

    def fake(prompt, tier, purpose, on_usage, images=None, **kw):
        seen["purpose"] = purpose
        yield "{}"

    monkeypatch.setattr(ai, "stream_answer", fake)
    with TestClient(app) as c:
        c.post("/api/auth/login", json={"email": "owner@uni.edu", "password": "owner pass 1"}, headers=H)
        assert c.post("/api/ai/json", json={"prompt": "You are the Novelty module", "purpose": "novelty"}, headers=H).status_code == 200
        assert seen["purpose"] == "novelty"


def test_version1_catalogs_are_upgraded_without_losing_edits():
    """A catalog saved before version 2 keeps the user's edits and gains the parts for every kind of project."""
    from app.main import upgrade_catalog_data, upgrade_categories_data
    v1 = [dict(r, provides=dict(r["provides"])) for r in SEED["CATALOG"] if not r.get("since")]
    for r in v1:
        for k in SEED["V2_KEYS"]:
            r["provides"].pop(k, None)
    v1[0]["cost"] = 1.25                      # a user's own price
    v1 = [r for r in v1 if r["id"] != "R-UNO"] + [{"id": "R-MINE", "name": "Lab stock", "category": "mcu", "provides": {"mcu": []}, "requires": []}]
    data = {"items": v1}
    assert upgrade_catalog_data(data) and data["version"] == SEED["CATALOG_VERSION"]
    ids = [r["id"] for r in data["items"]]
    assert "R-UNO" not in ids and "R-MINE" in ids and data["items"][0]["cost"] == 1.25
    assert {r["id"] for r in SEED["CATALOG"] if r.get("since") == 2} <= set(ids)
    esp = next(r for r in data["items"] if r["id"] == "R-ESP32")
    assert "bluetooth_link" in esp["provides"] and "i2s_host" in esp["provides"]
    assert not upgrade_catalog_data(data)     # idempotent
    cats = {"items": [c for c in SEED["CATEGORIES"] if c["id"] in ("sensor", "mcu")]}
    assert upgrade_categories_data(cats) and {c["id"] for c in cats["items"]} == {c["id"] for c in SEED["CATEGORIES"]}


def test_saved_version1_documents_are_upgraded_at_startup():
    from app.core import Document, SessionLocal
    from app.main import upgrade_documents
    old = [dict(r, provides={k: v for k, v in r["provides"].items() if k not in SEED["V2_KEYS"]}) for r in SEED["CATALOG"] if not r.get("since")]
    with SessionLocal() as db:
        for path, data in (("data/users/u-old/catalog", {"items": old}), ("data/users/u-old/categories", {"items": SEED["CATEGORIES"][:10]})):
            row = db.get(Document, path)
            if row:
                db.delete(row)
                db.commit()
            db.add(Document(path=path, collection="data/users/u-old", doc_id=path.rsplit("/", 1)[1], owner_id=None, data=data, version=1))
        db.commit()
        upgrade_documents(db)
        cat, cats = db.get(Document, "data/users/u-old/catalog"), db.get(Document, "data/users/u-old/categories")
        assert cat.data["version"] == SEED["CATALOG_VERSION"] and cat.version == 2 and len(cat.data["items"]) == len(SEED["CATALOG"])
        assert len(cats.data["items"]) == len(SEED["CATEGORIES"])
        upgrade_documents(db)
        assert db.get(Document, "data/users/u-old/catalog").version == 2   # nothing to do the second time


def test_version2_catalog_gains_version3_parts_only():
    from app.main import upgrade_catalog_data
    v2 = [dict(r) for r in SEED["CATALOG"] if int(r.get("since") or 1) <= 2]
    v2[5]["cost"] = 9.99
    data = {"items": v2, "version": 2}
    assert upgrade_catalog_data(data) and data["version"] == SEED["CATALOG_VERSION"] == 3
    assert {r["id"] for r in data["items"]} == {r["id"] for r in SEED["CATALOG"]} and data["items"][5]["cost"] == 9.99
