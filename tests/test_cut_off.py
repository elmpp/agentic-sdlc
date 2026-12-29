"""A reply that ran out of output tokens is not a whole document: it's written again or goes to people as
cut off, never checked or judged as if it were complete. And the writers' limit is one the SDK allows."""

import dataclasses
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import httpx
import pytest

from tests import test_incidents as incidents
from tests.conftest import one_sender_is_enough
from tests.test_inception import vision  # noqa: F401  (a fixture)
from tests.test_roadmap import gov_root, make  # noqa: F401  (a fixture)
from valxel_sdlc import research
from valxel_sdlc.agent_calls import WRITER_MAX_TOKENS
from valxel_sdlc.gateway import PromptLayers, ProviderUnavailable
from valxel_sdlc.gateway.providers import (
    MAX_UNSTREAMED_TOKENS,
    AnthropicProvider,
    ModelRequest,
    OpenAICompatibleProvider,
)
from valxel_sdlc.inception.run import draft
from valxel_sdlc.ops.signals import from_alertmanager

LAYERS = PromptLayers(tools="", skills="S", constitution="C", product_context="P", feature_context="F", tail="T")


def cut_off(services, monkeypatch, phase: str, times: int) -> list:
    """The first `times` replies to the phase's writer run out of room halfway; returns the writer's requests."""
    stub, asked = services.gateway.providers["stub"], []
    real = stub.complete

    def complete(req):
        resp = real(req)
        if req.labels.get("phase") != phase or req.labels.get("agent") == "critic":
            return resp
        asked.append(req)
        if len(asked) > times:
            return resp
        half = resp.text[: len(resp.text) // 2]
        return dataclasses.replace(resp, text=half, output_tokens=req.max_tokens, cut_off=True)

    monkeypatch.setattr(stub, "complete", complete)
    return asked


def judged(services, monkeypatch, phase: str) -> list:
    """The critic's calls on the phase's document."""
    seen, real = [], services.gateway.complete

    def complete(tags, layers, **kw):
        if tags.phase == phase and tags.role == "critic":
            seen.append(tags)
        return real(tags, layers, **kw)

    monkeypatch.setattr(services.gateway, "complete", complete)
    return seen


# ------------------------------------------------------------------ the documents

def test_a_cut_off_document_is_written_again_from_the_start(engine, monkeypatch):
    asked = cut_off(engine.services, monkeypatch, "spec", times=1)
    fid = engine.start(product_id="FARM", title="Pest report")["feature_id"]
    while not asked:
        [p] = [p for p in engine.pending(fid) if p["type"] == "gate"]
        engine.decide(fid, p["interrupt_id"], {"decision": "approve", "approver": "lead"})
    assert len(asked) == 2 and "cut off at its limit of 32,768 output tokens" in asked[1].layers.tail
    assert "previous_draft" not in asked[1].layers.tail  # half a document isn't revised
    assert not [p for p in engine.pending(fid) if p["type"] == "escalation"]


def test_a_document_cut_off_every_time_reaches_people_as_cut_off_and_is_never_judged(engine, monkeypatch):
    asked = cut_off(engine.services, monkeypatch, "discovery", times=99)
    critic = judged(engine.services, monkeypatch, "discovery")
    fid = engine.start(product_id="FARM", title="Pest report")["feature_id"]
    [esc] = [p for p in engine.pending(fid) if p["type"] == "escalation"]
    assert esc["phase"] == "discovery" and asked and not critic
    [finding] = esc["findings"]
    assert finding.startswith("The reply was cut off at its limit of 32,768 output tokens")


def test_a_cut_off_inception_document_is_never_judged(services, monkeypatch, vision):  # noqa: F811
    cut_off(services, monkeypatch, "inception_brief", times=99)
    critic = judged(services, monkeypatch, "inception_brief")
    d = draft(services, vision, "brief", max_loops=2)
    assert d.status == "escalated" and not critic
    [finding] = d.findings
    assert "cut off at its limit" in finding


def test_a_cut_off_research_note_doesnt_pass(services, monkeypatch, vision):  # noqa: F811
    from valxel_sdlc.inception import run as inception_run

    monkeypatch.setattr(research, "check", lambda *a, **kw: [])  # the half there is would pass the checks
    cut_off(services, monkeypatch, "inception_research", times=99)
    note = inception_run.research(services, vision, max_loops=1)
    assert note.status == "escalated" and "cut off at its limit" in note.findings[0]


def test_a_cut_off_initiative_shows_people_that_it_is(tmp_path, gov_root, monkeypatch):  # noqa: F811
    eng, svc = make(tmp_path, gov_root)
    cut_off(svc, monkeypatch, "initiative", times=99)
    iid = eng.create_initiative(product_id="CLN", title="Walk-in intake", request="Register walk-ins",
                                created_by="maria")
    assert "cut off at its limit" in eng._state(iid)["findings"][0]


def test_a_cut_off_postmortem_is_never_judged(tmp_path, gov_root, monkeypatch):  # noqa: F811
    eng, svc = make(tmp_path, one_sender_is_enough(gov_root))
    incidents.released_feature(eng)
    asked = cut_off(svc, monkeypatch, "postmortem", times=99)
    critic = judged(svc, monkeypatch, "postmortem")
    [iid] = eng.ingest(from_alertmanager(incidents.alert()))
    eng.ingest(from_alertmanager(incidents.alert(status="resolved")))
    incidents.later(monkeypatch, 11)
    eng.poke_now(iid)
    assert incidents.gate(eng, iid, "postmortem") and len(asked) == 2 and not critic
    assert "cut off at its limit" in eng._state(iid)["postmortem_review"]["findings"][0]


# ------------------------------------------------------------------ the providers

@pytest.mark.parametrize(("reason", "cut"), [("length", True), ("stop", False)])
def test_an_openai_compatible_reply_says_when_it_was_cut_off(reason, cut):
    reply = {"choices": [{"message": {"content": "x"}, "finish_reason": reason}], "usage": {}}
    p = OpenAICompatibleProvider("selfhosted", "http://x/v1", client=httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json=reply))))
    assert p.complete(ModelRequest(model="selfhosted/m", layers=LAYERS, workspace="w")).cut_off is cut


class ClaudeApi(BaseHTTPRequestHandler):
    """Just enough of the Messages API: replies as `server.mode` says, streamed when asked to."""

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        self.server.asked.append(body)
        mode = self.server.mode
        usage = {"input_tokens": 7, "output_tokens": 1}
        message = {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-sonnet-5-5", "content": [],
                   "stop_reason": None, "stop_sequence": None, "usage": usage}
        self.send_response(200)
        if not body.get("stream"):
            raw = json.dumps({**message, "content": [{"type": "text", "text": "Hello"}], "stop_reason": mode}).encode()
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        self.send_header("content-type", "text/event-stream")
        if mode == "dropped":
            self.send_header("content-length", "99999")  # more than ever comes
        self.end_headers()

        def send(kind, **data):
            self.wfile.write(f"event: {kind}\ndata: {json.dumps({'type': kind, **data})}\n\n".encode())

        send("message_start", message=message)
        send("content_block_start", index=0, content_block={"type": "text", "text": ""})
        send("content_block_delta", index=0, delta={"type": "text_delta", "text": "Hel"})
        if mode == "dropped":
            return
        if mode.endswith("_error"):
            send("error", error={"type": mode, "message": "no"})
            return
        send("content_block_delta", index=0, delta={"type": "text_delta", "text": "lo"})
        send("content_block_stop", index=0)
        send("message_delta", delta={"stop_reason": mode, "stop_sequence": None}, usage={"output_tokens": 42})
        send("message_stop")


@pytest.fixture
def claude():
    """The real SDK, talking to ClaudeApi."""
    anthropic = pytest.importorskip("anthropic")
    server = HTTPServer(("127.0.0.1", 0), ClaudeApi)
    server.asked, server.mode = [], "end_turn"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    client = anthropic.Anthropic(base_url=f"http://127.0.0.1:{server.server_port}", api_key="k", max_retries=0)

    def complete(mode, max_tokens=WRITER_MAX_TOKENS):
        server.mode = mode
        return AnthropicProvider(client=client, routed=False).complete(
            ModelRequest(model="anthropic/claude-sonnet-5-5", layers=LAYERS, workspace="w", max_tokens=max_tokens))

    yield SimpleNamespace(complete=complete, asked=server.asked)
    server.shutdown()
    server.server_close()


def test_the_sdk_takes_the_writers_limit_and_the_reply_comes_back_whole(claude):
    resp = claude.complete("end_turn")
    assert (resp.text, resp.output_tokens, resp.input_tokens, resp.cut_off) == ("Hello", 42, 7, False)
    assert resp.request_id == "msg_1" and resp.served_model == "claude-sonnet-5-5"
    [asked] = claude.asked
    assert asked["stream"] is True and asked["max_tokens"] == WRITER_MAX_TOKENS


def test_a_smaller_reply_isnt_streamed_up_to_what_the_sdk_allows(claude):
    assert claude.complete("end_turn", max_tokens=MAX_UNSTREAMED_TOKENS).text == "Hello"
    assert not claude.asked[0].get("stream")


@pytest.mark.parametrize("max_tokens", [4096, WRITER_MAX_TOKENS])
@pytest.mark.parametrize("reason", ["max_tokens", "model_context_window_exceeded"])
def test_a_claude_reply_says_when_it_was_cut_off(claude, reason, max_tokens):
    assert claude.complete(reason, max_tokens=max_tokens).cut_off is True


@pytest.mark.parametrize("mode", ["overloaded_error", "rate_limit_error", "api_error", "dropped"])
def test_a_stream_that_breaks_off_is_unavailable_so_a_fallback_can_take_it(claude, mode):
    with pytest.raises(ProviderUnavailable):
        claude.complete(mode)


def test_a_refused_request_isnt_unavailable(claude):
    with pytest.raises(Exception) as e:
        claude.complete("invalid_request_error")
    assert not isinstance(e.value, ProviderUnavailable)
