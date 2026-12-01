"""Claude API calls (Messages API with optional live web search), what the server knows about its AI connection, and
the administrator's live check. The API key is only ever read from settings; nothing here returns or logs it."""
from __future__ import annotations

import json
import queue
import re
import threading
import time

from .core import settings

try:
    import anthropic
except ImportError:  # pragma: no cover
    anthropic = None

WEB_RULES = {
    "discovery": "\nCheck each item with the web search tool before listing it, and add the field \"url\" with the address of the page you relied on. Prefer official pages: the university, the publisher, the patent office or the project repository.",
    "parts": "\nUse the web search tool to check current listings at mainstream distributors, and add the fields \"url\" (the page you used) and \"supplier\" for each item. Prices are still estimates for a single unit.",
    "novelty": "\nUse the web search tool to look for projects and products like this one that already offer each feature before you propose it. Propose only features you did not find in them, and list in \"sources\" the pages you checked.",
    "idea": "\nUse the web search tool to look for projects, papers, patents and products that already do the new idea before you propose it. If you find one, change the idea and search again. List in \"sources\" the pages you checked.",
}
KNOWLEDGE_ONLY = re.compile(r"Using only your own knowledge \((?:you have )?no web access in this task\),\s*")

WEB_PURPOSES = ("discovery", "parts", "inspire", "novelty", "idea")
SOURCES_MARK = "\u0000CF-SOURCES:"
ERROR_MARK = "\u0000CF-ERROR:"
# sent while nothing else is (a web search is running), so the proxy in front of the server never sees an idle answer;
# the web client removes it
HEARTBEAT = "\u0000CF-HB\u0000"
WEB_RETRY_AFTER = 3600   # after the organisation refused web search, answer without it for an hour, then try again

# What this server process has learned about its AI connection since it started (never the key itself).
STATE = {"last_ok": None, "last_error": None, "web_off_until": 0.0, "web_off_reason": "", "last_check": None}
_lock = threading.Lock()


class WebSearchOff(Exception):
    """The organisation behind the key has web search switched off."""


def available() -> bool:
    return bool(anthropic) and bool(settings.anthropic_api_key)


def web_allowed() -> bool:
    """Web search is on in the settings and the organisation has not refused it in the last hour."""
    return bool(settings.web_search) and time.time() >= STATE["web_off_until"]


def web_active() -> bool:
    return available() and web_allowed()


def key_hint() -> str:
    """The last four characters, so an administrator can tell which key is set; nothing more of it."""
    k = (settings.anthropic_api_key or "").strip()
    return "…" + k[-4:] if len(k) >= 16 else ""


def model_for(tier: str) -> str:
    return {"quick": settings.model_quick, "complex": settings.model_complex}.get(tier, settings.model_default)


def adapt_prompt(prompt: str, purpose: str) -> str:
    return KNOWLEDGE_ONLY.sub("Using the web search tool to find and check real sources, ", prompt) + WEB_RULES.get(purpose, "")


def _clip(s, n=240) -> str:
    s = re.sub(r"sk-ant-[A-Za-z0-9_\-]+", "sk-ant-…", str(s or ""))   # an error message never carries a key onwards
    return s if len(s) <= n else s[: n - 1] + "…"


def _error_parts(exc):
    body = getattr(exc, "body", None)
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, dict):
        return str(err.get("type") or ""), str(err.get("message") or "")
    return "", str(getattr(exc, "message", "") or exc)


def error_message(exc) -> str:
    return _clip(_error_parts(exc)[1])


def error_code(exc) -> str:
    """One stable code per kind of failure; the web client words each one for the person who sees it."""
    if anthropic is None:
        return "sampling_disabled"
    if isinstance(exc, WebSearchOff):
        return "web_search_disabled"
    timeout_cls = getattr(anthropic, "APITimeoutError", None)
    if timeout_cls and isinstance(exc, timeout_cls):
        return "timeout"
    conn_cls = getattr(anthropic, "APIConnectionError", None)
    if conn_cls and isinstance(exc, conn_cls):
        return "network"
    status = int(getattr(exc, "status_code", 0) or 0)
    kind, msg = _error_parts(exc)
    if not status and not kind and not isinstance(exc, getattr(anthropic, "APIError", ())):
        return "failed"
    low = msg.lower()
    if status == 401 or kind == "authentication_error":
        return "key_rejected"
    if status == 402 or kind == "billing_error" or re.search(r"credit balance|billing|purchase credits|spend (limit|cap)|payment", low):
        return "no_credit"
    if re.search(r"web[ _]?search", low) and (status in (400, 403) or kind in ("invalid_request_error", "permission_error")):
        return "web_search_disabled"
    if status == 403 or kind == "permission_error":
        return "permission_denied"
    if status == 404 or kind == "not_found_error":
        return "model_unavailable"
    if status == 429 or kind == "rate_limit_error":
        return "rate_limited"
    if status in (503, 529) or kind == "overloaded_error":
        return "overloaded"
    if status in (408, 504) or kind == "timeout_error":
        return "timeout"
    if status == 413 or kind == "request_too_large":
        return "too_large"
    if status == 400 or kind == "invalid_request_error":
        return "bad_request"
    return "failed"


def mark_ok():
    with _lock:
        STATE["last_ok"] = time.time()


def mark_error(code: str):
    with _lock:
        STATE["last_error"] = {"code": code, "at": time.time()}


def _web_off(message: str):
    with _lock:
        STATE["web_off_until"] = time.time() + WEB_RETRY_AFTER
        STATE["web_off_reason"] = _clip(message)


def _web_on():
    with _lock:
        STATE["web_off_until"], STATE["web_off_reason"] = 0.0, ""


def _get(obj, key):
    return obj.get(key) if isinstance(obj, dict) else getattr(obj, key, None)


def collect_sources(message, out: list) -> list:
    """Every page the web search returned and every page the answer cited, so the page can check the links in the answer."""
    for block in _get(message, "content") or []:
        kind = _get(block, "type")
        if kind == "web_search_tool_result":
            results = _get(block, "content")
            if isinstance(results, list):
                for r in results:
                    url = _get(r, "url")
                    if _get(r, "type") == "web_search_result" and url:
                        out.append({"url": str(url)[:600], "title": str(_get(r, "title") or "")[:300]})
        elif kind == "text":
            for c in _get(block, "citations") or []:
                url = _get(c, "url")
                if url:
                    out.append({"url": str(url)[:600], "title": str(_get(c, "title") or "")[:300]})
    return out


def sources_trailer(sources: list) -> str:
    seen, unique = set(), []
    for s in sources:
        if s["url"] not in seen:
            seen.add(s["url"])
            unique.append(s)
    return SOURCES_MARK + json.dumps(unique[:300], ensure_ascii=False)


def web_tool(max_uses=None) -> dict:
    return {"type": settings.web_search_tool, "name": "web_search", "max_uses": max_uses or settings.web_search_max_uses}


def _content(prompt, images):
    if not images:
        return prompt
    content = [{"type": "image", "source": {"type": "base64", "media_type": im["media_type"], "data": im["data"]}} for im in images[:6]]
    content.append({"type": "text", "text": prompt})
    return content


def _turns(client, prompt, images, model, max_tokens, on_usage, web):
    kwargs = {"model": model, "max_tokens": max_tokens}
    if web:
        kwargs["tools"] = [web_tool()]
    messages = [{"role": "user", "content": _content(prompt, images)}]
    sources: list = []
    started = False
    for _ in range(4):
        try:
            with client.messages.stream(messages=messages, **kwargs) as stream:
                for text in stream.text_stream:
                    started = True
                    yield text
                final = stream.get_final_message()
        except Exception as exc:
            if web and not started and error_code(exc) == "web_search_disabled":
                _web_off(error_message(exc))
                raise WebSearchOff() from exc
            raise
        on_usage(final, model)
        if web:
            collect_sources(final, sources)
        if getattr(final, "stop_reason", None) == "pause_turn":
            messages = messages + [{"role": "assistant", "content": [b.model_dump(exclude_none=True) for b in final.content]}]
            continue
        break
    if web:
        yield sources_trailer(sources)


def stream_answer(prompt: str, tier: str, purpose: str, on_usage, images=None, require_web=False):
    """Yield the answer text as it streams. Long web-search turns that pause are resumed. When the organisation behind
    the key has web search switched off, the same question is answered without it (and without the trailer of pages,
    so the page marks the results as not checked), unless the page asked for a web search or nothing (require_web):
    then it fails with web_search_disabled instead of answering from the model's memory."""
    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    model = model_for(tier)
    max_tokens = 8000 if purpose in WEB_PURPOSES + ("sustain",) else 4000
    need_web = bool(require_web) and purpose in WEB_PURPOSES
    if web_allowed() and purpose in WEB_PURPOSES:
        try:
            yield from _turns(client, adapt_prompt(prompt, purpose), images, model, max_tokens, on_usage, True)
            return
        except WebSearchOff:
            if need_web:
                raise
    elif need_web:
        raise WebSearchOff()
    yield from _turns(client, prompt, images, model, max_tokens, on_usage, False)


def with_heartbeat(gen, every: float = None):
    """Pass on the pieces of gen as they come, from a worker thread; when nothing arrives for `every` seconds (a web
    search is running), send HEARTBEAT instead, so no proxy closes the answer as idle. Errors are raised here."""
    every = settings.ai_heartbeat_seconds if every is None else every
    q: queue.Queue = queue.Queue()
    stop = threading.Event()

    def work():
        try:
            for piece in gen:
                if stop.is_set():
                    break
                q.put(("data", piece))
        except BaseException as exc:  # handed to the reader, which raises it
            q.put(("error", exc))
        finally:
            try:
                gen.close()   # a reader that left early closes the request to the API
            except Exception:
                pass
            q.put(("done", None))

    threading.Thread(target=work, name="ai-answer", daemon=True).start()
    try:
        while True:
            try:
                kind, value = q.get(timeout=every)
            except queue.Empty:
                yield HEARTBEAT
                continue
            if kind == "data":
                yield value
            elif kind == "error":
                raise value
            else:
                return
    finally:
        stop.set()


# ---------------------------------------------------------------- the administrator's live check
CHECK_PROMPT = "Reply with the single word OK."
WEB_CHECK_PROMPT = ("Use the web search tool exactly once to search for \"Sultan Qaboos University\", "
                    "then reply with only the title of the first result.")


def _searches(message) -> int:
    stu = _get(_get(message, "usage"), "server_tool_use")
    return int(_get(stu, "web_search_requests") or 0) if stu is not None else 0


def check(web: bool, client_factory=None) -> dict:
    """One very small request with the model most features use and, when asked, one with a single web search (it costs
    one search). Returns what the administrator needs to see, never the key."""
    out = {"at": time.time(), "configured": available(), "model": settings.model_default}
    if anthropic is None:
        out.update(ok=False, code="sdk_missing")
    elif not settings.anthropic_api_key:
        out.update(ok=False, code="no_key")
    else:
        make = client_factory or (lambda: anthropic.Anthropic(api_key=settings.anthropic_api_key, max_retries=1, timeout=90.0))
        client = make()
        t0 = time.time()
        try:
            client.messages.create(model=settings.model_default, max_tokens=8, messages=[{"role": "user", "content": CHECK_PROMPT}])
            out.update(ok=True, ms=int((time.time() - t0) * 1000))
            mark_ok()
        except Exception as exc:
            out.update(ok=False, code=error_code(exc), detail=error_message(exc))
            mark_error(out["code"])
        if web and out.get("ok"):
            w = {"enabled": bool(settings.web_search), "tool": settings.web_search_tool}
            if settings.web_search:
                t0 = time.time()
                try:
                    msg = client.messages.create(model=settings.model_default, max_tokens=400, tools=[web_tool(1)],
                                                 messages=[{"role": "user", "content": WEB_CHECK_PROMPT}])
                    results, searches = len(collect_sources(msg, [])), _searches(msg)
                    w.update(ok=results > 0, searches=searches, results=results, ms=int((time.time() - t0) * 1000))
                    if results:
                        _web_on()
                    else:
                        w["code"] = "no_results" if searches else "not_used"
                except Exception as exc:
                    code = error_code(exc)
                    w.update(ok=False, code=code, detail=error_message(exc))
                    if code == "web_search_disabled":
                        _web_off(error_message(exc))
            out["web"] = w
    with _lock:
        STATE["last_check"] = out
    return out


def status() -> dict:
    with _lock:
        s = dict(STATE)
    now = time.time()
    return {
        "configured": available(), "sdk": bool(anthropic), "keyHint": key_hint() if available() else "",
        "models": {"default": settings.model_default, "quick": settings.model_quick, "complex": settings.model_complex},
        "webSearch": {"setting": bool(settings.web_search), "active": web_active(), "tool": settings.web_search_tool,
                      "maxUses": settings.web_search_max_uses,
                      "offFor": max(0, int(s["web_off_until"] - now)) if s["web_off_until"] > now else 0,
                      "offReason": s["web_off_reason"] if s["web_off_until"] > now else ""},
        "lastOk": s["last_ok"], "lastError": s["last_error"], "lastCheck": s["last_check"],
    }
