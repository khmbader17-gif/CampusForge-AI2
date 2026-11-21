"""The pages a web search returned travel with the answer, so the page can accept only links that the search found."""
import json
from types import SimpleNamespace

from app import ai
from app.core import settings


def ns(**k):
    return SimpleNamespace(**k)


SEARCH = ns(type="web_search_tool_result", tool_use_id="srvtoolu_1", content=[
    ns(type="web_search_result", url="https://www.example.edu/air", title="Campus Air Network", page_age=None),
    ns(type="web_search_result", url="https://github.com/openaq/openaq-api", title="OpenAQ API"),
])
TEXT = ns(type="text", text='{"items":[]}', citations=[ns(type="web_search_result_location", url="https://arxiv.org/abs/1811.08145", title="Spare Parts Pooling", cited_text="...")])


def test_collect_sources_from_objects_and_dicts():
    out = ai.collect_sources(ns(content=[ns(type="server_tool_use"), SEARCH, TEXT]), [])
    assert [s["url"] for s in out] == ["https://www.example.edu/air", "https://github.com/openaq/openaq-api", "https://arxiv.org/abs/1811.08145"]
    as_dict = {"content": [{"type": "web_search_tool_result", "content": [{"type": "web_search_result", "url": "https://a.example/x", "title": "A"}]},
                           {"type": "web_search_tool_result", "content": {"type": "web_search_tool_result_error", "error_code": "max_uses_exceeded"}},
                           {"type": "text", "citations": None}]}
    assert ai.collect_sources(as_dict, []) == [{"url": "https://a.example/x", "title": "A"}]


def test_trailer_is_unique_and_parseable():
    t = ai.sources_trailer([{"url": "https://a.example/x", "title": "A"}, {"url": "https://a.example/x", "title": "A again"}])
    assert t.startswith(ai.SOURCES_MARK)
    assert json.loads(t[len(ai.SOURCES_MARK):]) == [{"url": "https://a.example/x", "title": "A"}]


class FakeStream:
    def __init__(self, final):
        self.final, self.text_stream = final, iter(['{"items":', '[]}'])

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get_final_message(self):
        return self.final


def fake_client(turns, seen):
    class Messages:
        def stream(self, messages, **kwargs):
            seen.append(kwargs)
            return FakeStream(turns.pop(0))

    class Client:
        def __init__(self, api_key=None):
            self.messages = Messages()
    return Client


def run(monkeypatch, purpose, turns, web=True):
    seen = []
    monkeypatch.setattr(ai, "anthropic", ns(Anthropic=fake_client(turns, seen)))
    monkeypatch.setattr(settings, "anthropic_api_key", "test-key", raising=False)
    monkeypatch.setattr(settings, "web_search", web, raising=False)
    out = "".join(ai.stream_answer("Using only your own knowledge (you have no web access in this task), list work.", "default", purpose, lambda *a: None))
    return out, seen


def test_web_answer_ends_with_the_pages_of_every_turn(monkeypatch):
    turns = [ns(content=[SEARCH], stop_reason="pause_turn", usage=None, model_dump=None), ns(content=[TEXT], stop_reason="end_turn", usage=None)]
    turns[0].content = [SimpleNamespace(**vars(SEARCH), model_dump=lambda **k: {"type": "web_search_tool_result"})]
    out, seen = run(monkeypatch, "discovery", turns)
    text, _, tail = out.partition(ai.SOURCES_MARK)
    assert text == '{"items":[]}{"items":[]}'
    assert [s["url"] for s in json.loads(tail)] == ["https://www.example.edu/air", "https://github.com/openaq/openaq-api", "https://arxiv.org/abs/1811.08145"]
    assert seen[0]["tools"][0]["name"] == "web_search"


def test_no_trailer_without_web_search(monkeypatch):
    out, seen = run(monkeypatch, "extract", [ns(content=[TEXT], stop_reason="end_turn", usage=None)])
    assert ai.SOURCES_MARK not in out and "tools" not in seen[0]
    out, seen = run(monkeypatch, "discovery", [ns(content=[TEXT], stop_reason="end_turn", usage=None)], web=False)
    assert ai.SOURCES_MARK not in out and "tools" not in seen[0]
