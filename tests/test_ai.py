import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from latexjournaleditor.ai import assist, providers
from latexjournaleditor.core.settings import DEFAULTS, Settings


@pytest.fixture
def server():
    seen = {}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.end_headers()
            for t in seen["parts"]:
                self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": {"content": t}}]}).encode() + b"\n\n")
            self.wfile.write(b"data: [DONE]\n\n")

    s = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    seen["url"] = f"http://127.0.0.1:{s.server_port}/v1"
    yield seen
    s.shutdown()


def test_off_by_default(tmp_path):
    assert DEFAULTS["ai.provider"] == "off"
    assert providers.from_settings(Settings(tmp_path / "s.json")) is None


def test_local_and_remote():
    assert not providers.Compatible("http://localhost:11434/v1").remote
    assert not providers.Compatible("http://127.0.0.1:1/v1").remote
    assert providers.Compatible("https://example.org/v1").remote
    assert providers.Compatible("http://localhost.example.org/v1").remote
    with pytest.raises(providers.AIError, match="https"):
        providers.Compatible("http://example.org/v1", "m").ask("a", "b")


def test_proposal_roundtrip(server):
    old = "  We has shown that $x=1$ \\cite{a} gives 95.2\\%.\n"
    server["parts"] = ["<latex>We have shown that $x=1$ ", "\\cite{a} gives 95.2\\%.</latex>"]
    r = assist.request("grammar", old)
    p = assist.run(providers.Compatible(server["url"], "m"), r, old)
    assert p.new == "  We have shown that $x=1$ \\cite{a} gives 95.2\\%.\n"
    assert [(h.old, h.new) for h in p.hunks] == [("has", "have")]
    assert not p.alarms
    assert server["body"]["messages"][1]["content"] == r.user  # what the user was shown is what is sent


def test_alarms_on_changed_content():
    a = assist.alarms("See \\cite{a} and $x=1$, 95.2\\%.", "See \\cite{b} and $x=2$, 96\\%.")
    assert len(a) == 6
    assert assist.alarms("fine", "broken {")


def test_answer_without_passage_changes_nothing():
    with pytest.raises(ValueError):
        assist.read_answer(assist.BY_ID["refine"], "text", "I cannot do that")
