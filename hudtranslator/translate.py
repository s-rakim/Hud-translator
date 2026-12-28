"""Google Translate, through the official Cloud API or the free web endpoint."""
from __future__ import annotations

from collections import OrderedDict

import requests

from .layout import normalized

CLOUD_URL = "https://translation.googleapis.com/language/translate/v2"
WEB_URL = "https://translate.googleapis.com/translate_a/single"

# Cloud Translation takes 128 strings per call and recommends 5,000 characters.
CLOUD_MAX_ITEMS = 128
CLOUD_MAX_CHARS = 5000
WEB_MAX_CHARS = 1500


class TranslateError(Exception):
    """Carries a message written for the user."""

    def __init__(self, message: str, retry: bool = True, limited: bool = False):
        super().__init__(message)
        self.retry = retry
        self.limited = limited


def batches(texts: list[str], max_items: int, max_chars: int) -> list[list[str]]:
    out: list[list[str]] = []
    size = 0
    for text in texts:
        if not out or len(out[-1]) >= max_items or size + len(text) > max_chars:
            out.append([])
            size = 0
        out[-1].append(text)
        size += len(text)
    return out


class CloudBackend:
    name = "cloud"

    def __init__(self, api_key: str, url: str = CLOUD_URL, session=None):
        self.url = url
        self.session = session or requests.Session()
        self.headers = {"X-Goog-Api-Key": api_key}

    def translate(self, texts: list[str], source: str, target: str) -> list[str]:
        out: list[str] = []
        for batch in batches(texts, CLOUD_MAX_ITEMS, CLOUD_MAX_CHARS):
            body = {"q": batch, "target": target, "format": "text"}
            if source != "auto":
                body["source"] = source
            reply = _send(self.session, "POST", self.url, json=body, headers=self.headers)
            if reply.status_code != 200:
                raise self._error(reply)
            try:
                items = reply.json()["data"]["translations"]
                result = [item["translatedText"] for item in items]
            except (ValueError, KeyError, TypeError):
                raise TranslateError("Google sent a reply that could not be read.") from None
            if len(result) != len(batch):
                raise TranslateError("Google sent an incomplete reply.")
            out += result
        return out

    @staticmethod
    def _error(reply) -> TranslateError:
        try:
            error = reply.json()["error"]
            detail = str(error.get("message", ""))
            reasons = {str(e.get("reason", "")) for e in error.get("errors", [])}
        except (ValueError, KeyError, TypeError, AttributeError):
            detail, reasons = "", set()
        if reply.status_code == 429 or any("imitExceeded" in r for r in reasons):
            return TranslateError("Your Google Cloud quota is used up for now.", limited=True)
        if "API key" in detail:
            return TranslateError("Google rejected the API key. Check it in Settings.", retry=False)
        if reply.status_code == 403:
            return TranslateError(
                "Google refused the request. Check that Cloud Translation and billing "
                "are enabled for this key.", retry=False)
        if reply.status_code == 400:
            return TranslateError(f"Google could not translate this: {detail or 'bad request'}")
        return TranslateError(f"Google Translate returned error {reply.status_code}.")


class WebBackend:
    """The keyless endpoint used by the Translate browser widgets.

    Undocumented, and Google answers with 429 or a captcha redirect when one
    address asks too often.
    """
    name = "web"

    def __init__(self, url: str = WEB_URL, session=None):
        self.url = url
        self.session = session or requests.Session()

    def translate(self, texts: list[str], source: str, target: str) -> list[str]:
        # Newlines separate the items, so they can't also appear inside one.
        texts = [" ".join(t.split()) for t in texts]
        out: list[str] = []
        for batch in batches(texts, 64, WEB_MAX_CHARS):
            lines = self._request("\n".join(batch), source, target).split("\n")
            if len(lines) != len(batch):
                lines = [self._request(t, source, target).replace("\n", " ") for t in batch]
            out += [line.strip() for line in lines]
        return out

    def _request(self, text: str, source: str, target: str) -> str:
        reply = _send(
            self.session, "POST", self.url,
            params={"client": "gtx", "sl": source, "tl": target, "dt": "t"},
            data={"q": text}, allow_redirects=False)
        if reply.status_code == 429 or 300 <= reply.status_code < 400:
            raise TranslateError(
                "Google is limiting free requests from your network.", limited=True)
        if reply.status_code != 200:
            raise TranslateError(f"Google Translate returned error {reply.status_code}.")
        try:
            return "".join(part[0] for part in reply.json()[0] if part[0])
        except (ValueError, KeyError, IndexError, TypeError):
            raise TranslateError("Google sent a reply that could not be read.") from None


def _send(session, method: str, url: str, **kwargs):
    try:
        return session.request(method, url, timeout=(4, 10), **kwargs)
    except requests.Timeout:
        raise TranslateError("Google Translate took too long to answer.") from None
    except requests.RequestException:
        raise TranslateError("Can't reach Google Translate. Check your connection.") from None


class Translator:
    """Caches results, so text that stays on screen is only ever sent once."""

    def __init__(self, backend, capacity: int = 4000):
        self.backend = backend
        self.capacity = capacity
        self._cache: OrderedDict[tuple, str] = OrderedDict()

    def translate(self, texts: list[str], source: str, target: str) -> list[str]:
        found: dict[str, str] = {}
        for text in texts:
            hit = self._cache.get((source, target, text))
            if hit is not None:
                self._cache.move_to_end((source, target, text))
                found[text] = hit
        missing = [t for t in dict.fromkeys(texts) if t not in found]
        if missing:
            for text, result in zip(missing, self.backend.translate(missing, source, target)):
                found[text] = result
                self._cache[(source, target, text)] = result
            while len(self._cache) > self.capacity:
                self._cache.popitem(last=False)
        return [found[t] for t in texts]


def make_backend(api_key: str):
    return CloudBackend(api_key) if api_key else WebBackend()


def is_noop(text: str, translation: str) -> bool:
    """True when the text was already in the target language."""
    return not translation or normalized(text) == normalized(translation)
