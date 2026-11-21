"""Claude API calls (Messages API with optional live web search)."""
from __future__ import annotations

import json
import re

from .core import settings

try:
    import anthropic
except ImportError:  # pragma: no cover
    anthropic = None

WEB_RULES = {
    "discovery": "\nCheck each item with the web search tool before listing it, and add the field \"url\" with the address of the page you relied on. Prefer official pages: the university, the publisher, the patent office or the project repository.",
    "parts": "\nUse the web search tool to check current listings at mainstream distributors, and add the fields \"url\" (the page you used) and \"supplier\" for each item. Prices are still estimates for a single unit.",
    "novelty": "\nUse the web search tool to look for projects and products like this one that already offer each feature before you propose it. Propose only features you did not find in them, and list in \"sources\" the pages you checked.",
}
KNOWLEDGE_ONLY = re.compile(r"Using only your own knowledge \((?:you have )?no web access in this task\),\s*")


def available() -> bool:
    return bool(anthropic) and bool(settings.anthropic_api_key)


def model_for(tier: str) -> str:
    return {"quick": settings.model_quick, "complex": settings.model_complex}.get(tier, settings.model_default)


def adapt_prompt(prompt: str, purpose: str) -> str:
    return KNOWLEDGE_ONLY.sub("Using the web search tool to find and check real sources, ", prompt) + WEB_RULES.get(purpose, "")


def error_code(exc) -> str:
    if anthropic is None:
        return "sampling_disabled"
    if isinstance(exc, anthropic.RateLimitError):
        return "rate_limited"
    if isinstance(exc, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return "sampling_disabled"
    if isinstance(exc, anthropic.NotFoundError):
        return "model_unavailable"
    if isinstance(exc, anthropic.BadRequestError):
        return "bad_request"
    if isinstance(exc, anthropic.APIConnectionError):
        return "network"
    if isinstance(exc, anthropic.APIStatusError) and getattr(exc, "status_code", 0) in (503, 529):
        return "overloaded"
    return "failed"


WEB_PURPOSES = ("discovery", "parts", "inspire", "novelty")
SOURCES_MARK = "\u0000CF-SOURCES:"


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


def stream_answer(prompt: str, tier: str, purpose: str, on_usage, images=None):
    """Yield the answer text as it streams. Long web-search turns that pause are resumed."""
    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    kwargs = {"model": model_for(tier), "max_tokens": 8000 if purpose in WEB_PURPOSES + ("sustain",) else 4000}
    web = bool(settings.web_search and purpose in WEB_PURPOSES)
    sources: list = []
    if web:
        prompt = adapt_prompt(prompt, purpose)
        kwargs["tools"] = [{"type": settings.web_search_tool, "name": "web_search", "max_uses": settings.web_search_max_uses}]
    content = prompt
    if images:
        content = [{"type": "image", "source": {"type": "base64", "media_type": im["media_type"], "data": im["data"]}} for im in images[:6]]
        content.append({"type": "text", "text": prompt})
    messages = [{"role": "user", "content": content}]
    for _ in range(4):
        with client.messages.stream(messages=messages, **kwargs) as stream:
            for text in stream.text_stream:
                yield text
            final = stream.get_final_message()
        on_usage(final, kwargs["model"])
        if web:
            collect_sources(final, sources)
        if getattr(final, "stop_reason", None) == "pause_turn":
            messages = messages + [{"role": "assistant", "content": [b.model_dump(exclude_none=True) for b in final.content]}]
            continue
        break
    if web:
        yield sources_trailer(sources)
