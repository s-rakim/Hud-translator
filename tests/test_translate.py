import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from hudtranslator.translate import (
    CloudBackend, TranslateError, Translator, WebBackend, batches, is_noop)


@pytest.fixture
def google():
    """A local server that records requests and plays back scripted replies."""
    calls, replies = [], []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            raw = self.rfile.read(int(self.headers["Content-Length"])).decode()
            calls.append((dict(self.headers), parse_qs(urlparse(self.path).query), raw))
            status, body = replies.pop(0)(raw)
            data = json.dumps(body).encode()
            self.send_response(status)
            if status == 302:
                self.send_header("Location", "/sorry/index")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server.calls, server.replies = calls, replies
    server.url = f"http://127.0.0.1:{server.server_port}/"
    yield server
    server.shutdown()


def cloud_ok(raw):
    return 200, {"data": {"translations": [{"translatedText": q.upper()} for q in json.loads(raw)["q"]]}}


def web_ok(raw):
    text = parse_qs(raw)["q"][0]
    return 200, [[[part, part.lower(), None] for part in text.upper().splitlines(True)], None, "es"]


def test_cloud_request_and_reply(google):
    google.replies.append(cloud_ok)
    assert CloudBackend("k3y", google.url).translate(["hola", "adiós"], "es", "en") == ["HOLA", "ADIÓS"]
    headers, query, raw = google.calls[0]
    assert headers["X-Goog-Api-Key"] == "k3y" and not query
    assert json.loads(raw) == {"q": ["hola", "adiós"], "target": "en", "format": "text", "source": "es"}


def test_cloud_leaves_source_out_when_detecting(google):
    google.replies.append(cloud_ok)
    CloudBackend("k", google.url).translate(["hola"], "auto", "en")
    assert "source" not in json.loads(google.calls[0][2])


@pytest.mark.parametrize("status,error,retry,limited,words", [
    (400, {"message": "API key not valid. Please pass a valid API key."}, False, False, "rejected the API key"),
    (403, {"message": "Cloud Translation API has not been used in project 1"}, False, False, "billing"),
    (403, {"message": "x", "errors": [{"reason": "userRateLimitExceeded"}]}, True, True, "quota"),
    (429, {"message": "slow down"}, True, True, "quota"),
    (503, {}, True, False, "503")])
def test_cloud_errors(google, status, error, retry, limited, words):
    google.replies.append(lambda raw: (status, {"error": error}))
    with pytest.raises(TranslateError, match=words) as caught:
        CloudBackend("k", google.url).translate(["hola"], "auto", "en")
    assert (caught.value.retry, caught.value.limited) == (retry, limited)


def test_web_keeps_items_apart(google):
    google.replies.append(web_ok)
    texts = ["primera línea", "segunda\nlínea", "tercera"]
    assert WebBackend(google.url).translate(texts, "auto", "en") == ["PRIMERA LÍNEA", "SEGUNDA LÍNEA", "TERCERA"]
    assert google.calls[0][1] == {"client": ["gtx"], "sl": ["auto"], "tl": ["en"], "dt": ["t"]}


def test_web_falls_back_to_single_requests_when_lines_go_missing(google):
    google.replies += [lambda raw: (200, [[["merged into one", "", None]]]), web_ok, web_ok]
    assert WebBackend(google.url).translate(["uno", "dos"], "es", "en") == ["UNO", "DOS"]


@pytest.mark.parametrize("status", [302, 429])
def test_web_captcha_redirect_counts_as_a_limit(google, status):
    google.replies.append(lambda raw: (status, {}))
    with pytest.raises(TranslateError) as caught:
        WebBackend(google.url).translate(["hola"], "auto", "en")
    assert caught.value.limited and len(google.calls) == 1


def test_offline_message():
    with pytest.raises(TranslateError, match="connection"):
        WebBackend("http://127.0.0.1:9/").translate(["hola"], "auto", "en")


class Counting:
    name = "counting"

    def __init__(self):
        self.sent = []

    def translate(self, texts, source, target):
        self.sent.append(list(texts))
        return [f"{target}:{t}" for t in texts]


def test_cache_only_sends_new_text():
    backend = Counting()
    translator = Translator(backend)
    assert translator.translate(["a", "b", "a"], "auto", "en") == ["en:a", "en:b", "en:a"]
    assert translator.translate(["b", "c"], "auto", "en") == ["en:b", "en:c"]
    assert translator.translate(["a"], "auto", "fr") == ["fr:a"]
    assert backend.sent == [["a", "b"], ["c"], ["a"]]


def test_cache_is_bounded_even_below_one_request():
    translator = Translator(Counting(), capacity=2)
    assert translator.translate(["a", "b", "c", "d"], "auto", "en")[0] == "en:a"
    assert len(translator._cache) == 2


def test_batches_respect_both_limits():
    assert batches(["aa", "bb", "cc"], 2, 100) == [["aa", "bb"], ["cc"]]
    assert batches(["aaa", "bbb", "c"], 9, 5) == [["aaa"], ["bbb", "c"]]
    assert batches(["x" * 50], 9, 5) == [["x" * 50]]
    assert batches([], 9, 5) == []


def test_text_already_in_the_target_language_is_skipped():
    assert is_noop("Start game", "Start game.")
    assert is_noop("???", "")
    assert not is_noop("はい", "Yes")
