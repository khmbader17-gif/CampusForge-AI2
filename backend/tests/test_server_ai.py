"""The server's connection to the Claude API: every kind of failure gets its own code, an organisation without web search
still gets answers (marked as not checked), long answers are kept alive, daily limits the administrator sets, and the
administrator's status and live check, which never show the key. The last test runs the real Anthropic SDK against a
small fake of the Messages API on this machine, so the codes are checked on the SDK's own errors."""
import json
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from app import ai
from app.core import AIRequest, Document, SessionLocal, settings
from app.main import _attempts, app, init_database
from test_staff import H, add_supervisor, as_admin

KEY = "sk-ant-api03-test-only-not-a-real-key-WXYZ"


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", KEY)
    monkeypatch.setattr(settings, "web_search", True)
    monkeypatch.setattr(ai, "STATE", {"last_ok": None, "last_error": None, "web_off_until": 0.0, "web_off_reason": "", "last_check": None})
    init_database()
    with SessionLocal() as s:
        s.query(AIRequest).delete()
        row = s.get(Document, "sys/ai_limits")
        if row:
            s.delete(row)
        s.commit()
    _attempts.clear()
    yield


class Err(Exception):
    """Shaped like the SDK's API errors: a status code and the JSON body the API sent."""

    def __init__(self, status, kind="", message=""):
        super().__init__(message)
        self.status_code, self.message = status, message
        self.body = {"type": "error", "error": {"type": kind, "message": message}} if kind or message else None


def test_each_failure_has_its_own_code():
    cases = [(Err(401, "authentication_error", "invalid x-api-key"), "key_rejected"),
             (Err(402, "billing_error", "There is an issue with your billing"), "no_credit"),
             (Err(400, "invalid_request_error", "Your credit balance is too low to access the Anthropic API."), "no_credit"),
             (Err(400, "invalid_request_error", "You have reached your specified workspace API usage limits. Spend limit reached"), "no_credit"),
             (Err(400, "invalid_request_error", "Web search is not enabled for this organization."), "web_search_disabled"),
             (Err(403, "permission_error", "Your API key does not have permission to use the specified resource."), "permission_denied"),
             (Err(404, "not_found_error", "model: claude-x"), "model_unavailable"),
             (Err(429, "rate_limit_error", "Number of request tokens has exceeded your per-minute rate limit"), "rate_limited"),
             (Err(529, "overloaded_error", "Overloaded"), "overloaded"),
             (Err(200, "overloaded_error", "Overloaded"), "overloaded"),          # an error event in the middle of a stream
             (Err(504, "timeout_error", "Request timed out"), "timeout"),
             (Err(413, "request_too_large", "Request exceeds the maximum allowed number of bytes."), "too_large"),
             (Err(400, "invalid_request_error", "messages: at least one message is required"), "bad_request"),
             (RuntimeError("boom"), "failed"), (ai.WebSearchOff(), "web_search_disabled")]
    for exc, code in cases:
        assert ai.error_code(exc) == code, (exc, code)
    assert "sk-ant" not in ai.error_message(Err(401, "authentication_error", "invalid x-api-key " + KEY)).replace("sk-ant-…", "")


class Stream:
    def __init__(self, pieces, final):
        self.text_stream, self.final = iter(pieces), final

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.final


def fake_client(script, calls):
    """script(kwargs) returns a Stream or raises, as the API would."""
    class Client:
        def __init__(self, api_key=None):
            self.messages = types.SimpleNamespace(stream=lambda **kw: calls.append(kw) or script(kw))
    return Client


DONE = types.SimpleNamespace(stop_reason="end_turn", usage=None, content=[])


def test_without_web_search_the_answer_still_comes(monkeypatch):
    calls = []

    def script(kw):
        if kw.get("tools"):
            raise Err(400, "invalid_request_error", "Web search is not enabled for this organization.")
        return Stream(['{"items": []}'], DONE)

    monkeypatch.setattr(ai.anthropic, "Anthropic", fake_client(script, calls))
    out = "".join(ai.stream_answer("Using only your own knowledge (you have no web access in this task), list work.", "default", "discovery", lambda *a: None))
    assert out == '{"items": []}' and ai.SOURCES_MARK not in out            # no trailer: the page marks the results Not checked
    assert calls[0].get("tools") and "tools" not in calls[1]
    assert calls[1]["messages"][0]["content"].startswith("Using only your own knowledge")   # the original wording, without web rules
    assert not ai.web_active() and ai.status()["webSearch"]["offFor"] > 3500 and "not enabled" in ai.status()["webSearch"]["offReason"]
    out = "".join(ai.stream_answer("Global Discovery module", "default", "discovery", lambda *a: None))
    assert len(calls) == 3 and "tools" not in calls[2]                       # for the next hour, no request asks for web search
    with TestClient(app) as c:
        assert c.get("/api/config").json()["webSearch"] is False
    ai.STATE["web_off_until"] = time.time() - 1                               # an hour later the server tries again
    assert ai.web_active()


def test_global_discovery_is_a_web_search_or_nothing(monkeypatch):
    """require_web: the new idea gets its own web rule; an organisation without web search gets an error, never an
    answer from the model's memory, and for the next hour no request reaches the API."""
    calls = []

    def script(kw):
        if kw.get("tools") and "Global Discovery module" in kw["messages"][0]["content"]:
            raise Err(400, "invalid_request_error", "Web search is not enabled for this organization.")
        return Stream(['{"title_en": "x"}'], DONE)

    monkeypatch.setattr(ai.anthropic, "Anthropic", fake_client(script, calls))
    idea = "You are the New Idea module of CampusForge AI.\nUsing only your own knowledge (no web access in this task), design one new project idea."
    out = "".join(ai.stream_answer(idea, "default", "idea", lambda *a: None, require_web=True))
    sent = calls[0]["messages"][0]["content"]
    assert calls[0]["tools"][0]["name"] == "web_search" and calls[0]["max_tokens"] == 8000 and out.startswith('{"title_en": "x"}')
    assert "Using the web search tool to find and check real sources, design one new project idea" in sent and sent.endswith(ai.WEB_RULES["idea"])
    with pytest.raises(ai.WebSearchOff):
        "".join(ai.stream_answer("You are the Global Discovery module", "default", "discovery", lambda *a: None, require_web=True))
    assert len(calls) == 2 and calls[1].get("tools") and not ai.web_active()   # no second request without web search
    with pytest.raises(ai.WebSearchOff):
        "".join(ai.stream_answer(idea, "default", "idea", lambda *a: None, require_web=True))
    assert len(calls) == 2
    "".join(ai.stream_answer("Global Discovery module", "default", "discovery", lambda *a: None))
    assert len(calls) == 3 and "tools" not in calls[2]                         # a project's own search still answers


def test_require_web_is_refused_before_it_counts(monkeypatch):
    seen = []

    def answer_kw(prompt, tier, purpose, on_usage, images=None, **kw):
        seen.append((purpose, kw.get("require_web")))
        yield '{"items": []}'

    monkeypatch.setattr(ai, "stream_answer", answer_kw)
    with TestClient(app) as admin:
        as_admin(admin)
        ask = lambda purpose, need: admin.post("/api/ai/json", json={"prompt": "x", "purpose": purpose, "require_web": need}, headers=H)
        monkeypatch.setattr(settings, "web_search", False)
        r = ask("discovery", True)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "web_setting_off"
        monkeypatch.setattr(settings, "web_search", True)
        ai.STATE["web_off_until"] = time.time() + 600
        r = ask("idea", True)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "web_search_disabled"
        assert ask("discovery", False).status_code == 200 and ask("generic", True).status_code == 200   # only web services can require it
        ai.STATE["web_off_until"] = 0.0
        assert ask("idea", True).status_code == 200
        assert seen == [("discovery", False), ("generic", False), ("idea", True)]
        assert admin.get("/api/admin/ai").json()["usage"]["day"]["requests"] == 3   # the refused ones did not count


def test_a_failure_after_the_answer_started_is_not_retried(monkeypatch):
    calls = []

    class Broken(Stream):
        def __init__(self):
            super().__init__([], DONE)

        @property
        def text_stream(self):
            yield '{"items": ['
            raise Err(200, "overloaded_error", "Overloaded")

        @text_stream.setter
        def text_stream(self, v):
            pass

    monkeypatch.setattr(ai.anthropic, "Anthropic", fake_client(lambda kw: Broken(), calls))
    got = []
    with pytest.raises(Err):
        for piece in ai.stream_answer("Global Discovery module", "default", "discovery", lambda *a: None):
            got.append(piece)
    assert got == ['{"items": ['] and len(calls) == 1 and ai.web_active()


def test_heartbeat_keeps_a_quiet_answer_alive():
    def slow():
        yield "a"
        time.sleep(0.35)
        yield "b"

    out = list(ai.with_heartbeat(slow(), every=0.1))
    assert out[0] == "a" and out[-1] == "b" and out.count(ai.HEARTBEAT) >= 2
    assert set(out[1:-1]) == {ai.HEARTBEAT}

    def broken():
        yield "x"
        raise Err(529, "overloaded_error", "Overloaded")

    seen = []
    with pytest.raises(Err):
        for piece in ai.with_heartbeat(broken(), every=5):
            seen.append(piece)
    assert seen == ["x"]

    closed = threading.Event()

    def endless():
        try:
            while True:
                yield "."
                time.sleep(0.01)
        finally:
            closed.set()

    g = ai.with_heartbeat(endless(), every=5)
    assert next(g) == "."
    g.close()                                                                  # the browser left
    assert closed.wait(2), "the request to the API is closed when nobody reads the answer any more"


def answer(prompt, tier, purpose, on_usage, images=None, **kw):
    on_usage(types.SimpleNamespace(usage=types.SimpleNamespace(input_tokens=100, output_tokens=20, server_tool_use=types.SimpleNamespace(web_search_requests=2))), "claude-test")
    yield '{"items": []}'


def refused(prompt, tier, purpose, on_usage, images=None, **kw):
    raise Err(400, "invalid_request_error", "Your credit balance is too low to access the Anthropic API.")
    yield ""


def test_daily_limits_set_by_the_administrator(monkeypatch):
    monkeypatch.setattr(ai, "stream_answer", answer)
    with TestClient(app) as admin, TestClient(app) as sup:
        as_admin(admin)
        add_supervisor(admin, sup)
        assert sup.put("/api/admin/ai/limits", json={"perUser": 1, "total": 0}, headers=H).status_code == 403
        assert admin.put("/api/admin/ai/limits", json={"perUser": -1, "total": 0}, headers=H).status_code == 422
        r = admin.put("/api/admin/ai/limits", json={"perUser": 1, "total": 0}, headers=H)
        assert r.status_code == 200 and r.json() == {"perUser": 1, "total": 0, "saved": True}
        assert sup.post("/api/ai/json", json={"prompt": "x"}, headers=H).text == '{"items": []}'
        r = sup.post("/api/ai/json", json={"prompt": "x"}, headers=H)
        assert r.status_code == 429 and r.json()["detail"]["code"] == "daily_limit"
        assert admin.post("/api/ai/json", json={"prompt": "x"}, headers=H).status_code == 200   # each account has its own allowance
        admin.put("/api/admin/ai/limits", json={"perUser": 0, "total": 2}, headers=H)
        r = sup.post("/api/ai/json", json={"prompt": "x"}, headers=H)
        assert r.status_code == 429 and r.json()["detail"]["code"] == "daily_total"           # two requests already today
        assert sup.get("/api/store/doc?path=sys/ai_limits").status_code in (400, 403)         # the store never serves it
        # a request the AI service refused does not use up the allowance
        admin.put("/api/admin/ai/limits", json={"perUser": 0, "total": 3}, headers=H)
        monkeypatch.setattr(ai, "stream_answer", refused)
        assert sup.post("/api/ai/json", json={"prompt": "x"}, headers=H).text == ai.ERROR_MARK + "no_credit"
        monkeypatch.setattr(ai, "stream_answer", answer)
        assert sup.post("/api/ai/json", json={"prompt": "x"}, headers=H).status_code == 200
        st = admin.get("/api/admin/ai").json()
        day = st["usage"]["day"]
        assert day["requests"] == 4 and day["ok"] == 3 and day["errors"] == {"no_credit": 1} and day["webSearches"] == 6 and day["accounts"] == 2
        assert day["inputTokens"] == 300 and st["lastError"]["code"] == "no_credit" and st["limits"]["total"] == 3


def test_status_never_shows_the_key(monkeypatch):
    with TestClient(app) as admin, TestClient(app) as sup:
        as_admin(admin)
        add_supervisor(admin, sup)
        assert sup.get("/api/admin/ai").status_code == 403 and sup.post("/api/admin/ai/check", json={}, headers=H).status_code == 403
        r = admin.get("/api/admin/ai")
        body = r.text
        assert r.status_code == 200 and KEY not in body and KEY[:-4] not in body
        st = r.json()
        assert st["configured"] is True and st["keyHint"] == "…WXYZ" and st["models"]["default"] == settings.model_default
        assert st["webSearch"]["setting"] is True and st["webSearch"]["active"] is True and st["limits"]["perUser"] == settings.ai_daily_limit
        monkeypatch.setattr(settings, "anthropic_api_key", "")
        st = admin.get("/api/admin/ai").json()
        assert st["configured"] is False and st["keyHint"] == "" and admin.get("/api/config").json()["ai"] is False
        assert admin.post("/api/admin/ai/check", json={"web": True}, headers=H).json()["code"] == "no_key"


class FakeMessages:
    def __init__(self, behaviour):
        self.behaviour, self.calls = behaviour, []

    def create(self, **kw):
        self.calls.append(kw)
        return self.behaviour(kw)


def test_the_live_check(monkeypatch):
    found = types.SimpleNamespace(content=[types.SimpleNamespace(type="web_search_tool_result", content=[
        types.SimpleNamespace(type="web_search_result", url="https://www.squ.edu.om/", title="Sultan Qaboos University")])],
        usage=types.SimpleNamespace(server_tool_use=types.SimpleNamespace(web_search_requests=1)))
    msgs = FakeMessages(lambda kw: found if kw.get("tools") else types.SimpleNamespace(content=[], usage=None))
    r = ai.check(True, client_factory=lambda: types.SimpleNamespace(messages=msgs))
    assert r["ok"] and r["web"]["ok"] and r["web"]["searches"] == 1 and r["web"]["results"] == 1
    assert msgs.calls[0]["max_tokens"] <= 16 and "tools" not in msgs.calls[0] and msgs.calls[1]["tools"][0]["max_uses"] == 1
    assert ai.status()["lastCheck"]["web"]["ok"] and ai.status()["lastOk"]

    def off(kw):
        if kw.get("tools"):
            raise Err(400, "invalid_request_error", "Web search is not enabled for this organization.")
        return types.SimpleNamespace(content=[], usage=None)
    r = ai.check(True, client_factory=lambda: types.SimpleNamespace(messages=FakeMessages(off)))
    assert r["ok"] and r["web"]["code"] == "web_search_disabled" and not ai.web_active()
    r = ai.check(True, client_factory=lambda: types.SimpleNamespace(messages=FakeMessages(lambda kw: found)))
    assert r["web"]["ok"] and ai.web_active()                                  # a check that searched turns web search back on

    def no_key(kw):
        raise Err(401, "authentication_error", "invalid x-api-key")
    msgs = FakeMessages(no_key)
    r = ai.check(True, client_factory=lambda: types.SimpleNamespace(messages=msgs))
    assert r["ok"] is False and r["code"] == "key_rejected" and "web" not in r and len(msgs.calls) == 1
    with TestClient(app) as admin:
        as_admin(admin)
        monkeypatch.setattr(ai, "check", lambda web, client_factory=None: {"ok": True, "web": {"ok": web}})
        assert admin.post("/api/admin/ai/check", json={"web": True}, headers=H).json() == {"ok": True, "web": {"ok": True}}
        for _ in range(11):
            admin.post("/api/admin/ai/check", json={}, headers=H)
        assert admin.post("/api/admin/ai/check", json={}, headers=H).status_code == 429   # the check is not a way to spend credit


# ---------------------------------------------------------------- the real SDK against a fake Messages API
def sse(events):
    return "".join("event: %s\ndata: %s\n\n" % (e["type"], json.dumps(e)) for e in events).encode()


def message_events(text, web=False, error_after=False):
    ev = [{"type": "message_start", "message": {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-test", "content": [],
                                                 "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 12, "output_tokens": 1}}}]
    i = 0
    if web:
        ev += [{"type": "content_block_start", "index": 0, "content_block": {"type": "server_tool_use", "id": "srvtoolu_1", "name": "web_search", "input": {}}},
               {"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": "{\"query\": \"campus air\"}"}},
               {"type": "content_block_stop", "index": 0},
               {"type": "content_block_start", "index": 1, "content_block": {"type": "web_search_tool_result", "tool_use_id": "srvtoolu_1", "content": [
                   {"type": "web_search_result", "url": "https://www.example.edu/air", "title": "Campus Air Network", "encrypted_content": "x", "page_age": None}]}},
               {"type": "content_block_stop", "index": 1}]
        i = 2
    ev += [{"type": "content_block_start", "index": i, "content_block": {"type": "text", "text": ""}},
           {"type": "content_block_delta", "index": i, "delta": {"type": "text_delta", "text": text[:5]}}]
    if error_after:
        return ev + [{"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}]
    ev += [{"type": "content_block_delta", "index": i, "delta": {"type": "text_delta", "text": text[5:]}},
           {"type": "content_block_stop", "index": i},
           {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None},
            "usage": {"output_tokens": 9, "server_tool_use": {"web_search_requests": 1 if web else 0}}},
           {"type": "message_stop"}]
    return ev


class FakeAPI(BaseHTTPRequestHandler):
    mode = "ok"
    seen = []

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        key = self.headers.get("x-api-key") or (self.headers.get("authorization") or "").replace("Bearer ", "", 1)   # newer SDKs send a bearer token
        FakeAPI.seen.append({"key": key, "tools": body.get("tools"), "stream": body.get("stream")})
        m = FakeAPI.mode
        errors = {"key": (401, "authentication_error", "invalid x-api-key"), "credit": (400, "invalid_request_error", "Your credit balance is too low to access the Anthropic API."),
                  "model": (404, "not_found_error", "model: claude-test")}
        if m in errors or (m == "noweb" and body.get("tools")):
            status, kind, msg = errors.get(m, (400, "invalid_request_error", "Web search is not enabled for this organization."))
            data = json.dumps({"type": "error", "error": {"type": kind, "message": msg}, "request_id": "req_test"}).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("x-should-retry", "false")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        text = '{"items": [{"title": "Campus Air Network"}]}'
        if not body.get("stream"):
            msg = {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-test", "stop_reason": "end_turn", "stop_sequence": None,
                   "content": [{"type": "text", "text": "OK"}], "usage": {"input_tokens": 12, "output_tokens": 1}}
            if body.get("tools"):
                msg["content"] = [{"type": "server_tool_use", "id": "srvtoolu_1", "name": "web_search", "input": {"query": "Sultan Qaboos University"}},
                                  {"type": "web_search_tool_result", "tool_use_id": "srvtoolu_1", "content": [
                                      {"type": "web_search_result", "url": "https://www.squ.edu.om/", "title": "Sultan Qaboos University", "encrypted_content": "x", "page_age": None}]},
                                  {"type": "text", "text": "Sultan Qaboos University"}]
                msg["usage"]["server_tool_use"] = {"web_search_requests": 1}
            data = json.dumps(msg).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        data = sse(message_events(text, web=bool(body.get("tools")), error_after=(m == "midstream")))
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture
def fake_api(monkeypatch):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeAPI)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:%d" % srv.server_address[1])
    FakeAPI.seen.clear()
    yield FakeAPI
    srv.shutdown()


def test_the_real_sdk_end_to_end(fake_api):
    with TestClient(app) as c:
        as_admin(c)
        ask = lambda purpose="discovery": c.post("/api/ai/json", json={"prompt": "Global Discovery module", "purpose": purpose}, headers=H).text
        fake_api.mode = "ok"
        text, _, tail = ask().partition(ai.SOURCES_MARK)
        assert json.loads(text)["items"][0]["title"] == "Campus Air Network" and json.loads(tail) == [{"url": "https://www.example.edu/air", "title": "Campus Air Network"}]
        assert fake_api.seen[-1]["key"] == KEY and fake_api.seen[-1]["tools"][0]["type"] == settings.web_search_tool and fake_api.seen[-1]["stream"] is True
        st = c.get("/api/admin/ai").json()
        assert st["usage"]["day"]["webSearches"] == 1 and st["usage"]["day"]["ok"] == 1 and st["lastOk"]
        for mode, code in (("key", "key_rejected"), ("credit", "no_credit"), ("model", "model_unavailable"), ("midstream", "overloaded")):
            fake_api.mode = mode
            assert ask().endswith(ai.ERROR_MARK + code), mode
        fake_api.mode = "noweb"
        out = ask()
        assert ai.SOURCES_MARK not in out and json.loads(out)["items"] and c.get("/api/config").json()["webSearch"] is False
        assert [bool(s["tools"]) for s in fake_api.seen[-2:]] == [True, False]
        fake_api.mode = "ok"
        r = c.post("/api/admin/ai/check", json={"web": True}, headers=H).json()
        assert r["ok"] and r["web"]["ok"] and r["web"]["results"] == 1 and c.get("/api/config").json()["webSearch"] is True
        fake_api.mode = "key"
        r = c.post("/api/admin/ai/check", json={"web": True}, headers=H).json()
        assert r["ok"] is False and r["code"] == "key_rejected" and KEY not in json.dumps(r)
        errors = c.get("/api/admin/ai").json()["usage"]["day"]["errors"]
        assert errors == {"key_rejected": 1, "no_credit": 1, "model_unavailable": 1, "overloaded": 1}


def test_new_accounts_can_use_the_whole_platform(monkeypatch):
    """For a fair, the administrator lets new accounts use the whole platform, AI included, within the daily limits."""
    import uuid
    monkeypatch.setattr(ai, "stream_answer", answer)
    page = lambda role: {"open": True, "message": "", "signup": "open", "newRole": role}
    with TestClient(app) as admin, TestClient(app) as judge, TestClient(app) as late, TestClient(app) as sup:
        as_admin(admin)
        add_supervisor(admin, sup, ["ideas_view", "student_page"])
        assert admin.put("/api/admin/student-page", json=page("admin"), headers=H).json()["detail"]["code"] == "bad_role"
        assert sup.put("/api/admin/student-page", json=page("student"), headers=H).json()["newRole"] == "student"   # a supervisor allowed to run the page
        r = judge.post("/api/auth/register", json={"email": "judge.%s@fair.example" % uuid.uuid4().hex[:6], "password": "judge pass 9", "name": "Judge"}, headers=H)
        assert r.status_code == 200 and r.json()["user"]["role"] == "student" and "discover" in r.json()["user"]["permissions"]
        assert judge.post("/api/ai/json", json={"prompt": "Global Discovery module", "purpose": "discovery"}, headers=H).text == '{"items": []}'
        assert judge.get("/api/admin/ai").status_code == 403 and judge.get("/api/admin/users").status_code == 403
        assert admin.get("/api/admin/ideas").json()["page"]["newRole"] == "student"
        assert admin.put("/api/admin/student-page", json=page("ideas"), headers=H).json()["newRole"] == "ideas"
        r = late.post("/api/auth/register", json={"email": "late.%s@fair.example" % uuid.uuid4().hex[:6], "password": "judge pass 9", "name": "Late"}, headers=H)
        assert r.json()["user"]["role"] == "ideas" and late.post("/api/ai/json", json={"prompt": "x"}, headers=H).status_code == 403
        assert judge.get("/api/me").json()["role"] == "student"                  # an account keeps the role it was given
        assert admin.put("/api/admin/student-page", json={"open": True, "message": "", "signup": "open"}, headers=H).json()["newRole"] == "ideas"   # older clients
