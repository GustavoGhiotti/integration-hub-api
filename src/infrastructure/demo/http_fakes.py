# KIT — copiar como está
"""Fakes HTTP do modo demo: intercepta requests.sessions.Session.send."""
import json as _json
import re
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import parse_qsl, urlsplit

from .errors import DemoNotCovered


@dataclass
class FakeRequest:
    method: str
    url: str
    headers: dict = field(default_factory=dict)
    params: dict = field(default_factory=dict)
    json: Any = None
    data: Any = None


@dataclass
class FakeResponse:
    status: int
    json: Any = None
    text: str = ""
    headers: dict | None = None


_registry: list = []  # (METHOD|"*", regex, fn)
_orig_send = None


def fake_http(method: str, url_regex: str):
    def deco(fn: Callable[[FakeRequest], FakeResponse]):
        _registry.append((method.upper(), re.compile(url_regex), fn))
        return fn
    return deco


def clear_fakes() -> None:
    _registry.clear()


def _to_fake_request(prepared) -> FakeRequest:
    headers = dict(prepared.headers or {})
    body = prepared.body
    if isinstance(body, bytes):
        body = body.decode("utf-8", "replace")
    parsed_json, data = None, body
    if body and "json" in str(headers.get("Content-Type", "")).lower():
        try:
            parsed_json, data = _json.loads(body), None
        except ValueError:
            pass
    return FakeRequest(
        method=(prepared.method or "").upper(),
        url=prepared.url,
        headers=headers,
        params=dict(parse_qsl(urlsplit(prepared.url).query)),
        json=parsed_json,
        data=data,
    )


def _build_response(fake: FakeResponse, prepared):
    import requests

    resp = requests.Response()
    resp.status_code = fake.status
    resp.headers.update(fake.headers or {})
    if fake.json is not None:
        resp._content = _json.dumps(fake.json).encode("utf-8")
        resp.headers.setdefault("Content-Type", "application/json")
    else:
        resp._content = fake.text.encode("utf-8")
    resp.encoding = "utf-8"
    resp.url = prepared.url
    resp.request = prepared
    return resp


def _fake_send(self, request, **kwargs):
    fake_req = _to_fake_request(request)
    for method, pattern, fn in _registry:
        if method in ("*", fake_req.method) and pattern.search(fake_req.url):
            return _build_response(fn(fake_req), request)
    raise DemoNotCovered(f"Sem fake HTTP para {fake_req.method} {fake_req.url}")


def install_http_fakes() -> None:
    global _orig_send
    if _orig_send is not None:
        return
    import requests

    _orig_send = requests.sessions.Session.send
    requests.sessions.Session.send = _fake_send


def uninstall_http_fakes() -> None:
    global _orig_send
    if _orig_send is None:
        return
    import requests

    requests.sessions.Session.send = _orig_send
    _orig_send = None
