import socket
from time import monotonic

import httpx
import pytest

from backend.engine.executor import NodeError
from backend.integrations.http import request_http, resolve_destination
from backend.schemas.workflows import HttpConfig


def records(*addresses):
    return [
        (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, 443))
        for ip in addresses
    ]


@pytest.mark.parametrize(
    "blocked",
    [
        "169.254.169.254",
        "127.0.0.1",
        "10.0.0.25",
        "::ffff:127.0.0.1",
        "224.0.0.1",
        "::",
    ],
)
def test_dns_answers_must_all_be_allowed(monkeypatch, blocked):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: records("93.184.215.14", blocked),
    )
    with pytest.raises(NodeError, match="network policy"):
        resolve_destination("api.example.test", 443, False)


def test_explicit_private_origin_still_blocks_link_local(monkeypatch):
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *_args, **_kwargs: records("169.254.169.254")
    )
    with pytest.raises(NodeError, match="network policy"):
        resolve_destination("api.example.test", 443, True)
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *_args, **_kwargs: records("127.0.0.1")
    )
    assert resolve_destination("api.example.test", 443, True) == "127.0.0.1"


def test_http_pins_the_checked_ip_and_uses_original_tls_identity(monkeypatch):
    called = []
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *_args, **_kwargs: records("93.184.215.14")
    )

    def handler(request):
        called.append(request)
        return httpx.Response(302, headers={"location": "http://127.0.0.1/private"})

    client = httpx.Client
    monkeypatch.setattr(
        "backend.integrations.http.httpx.Client",
        lambda **kwargs: client(transport=httpx.MockTransport(handler), **kwargs),
    )
    with pytest.raises(NodeError, match="HTTP returned status 302"):
        request_http(
            HttpConfig(url="https://api.example.test/path", method="GET"),
            None,
            "https://api.example.test/path",
            ["https://api.example.test"],
            monotonic() + 5,
        )

    assert len(called) == 1
    assert called[0].url.host == "93.184.215.14"
    assert called[0].headers["host"] == "api.example.test"
    assert called[0].extensions["sni_hostname"] == "api.example.test"


def test_probe_reports_status_and_form_is_encoded_without_bypassing_origin_policy(
    monkeypatch,
):
    requests = []
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *_args, **_kwargs: records("93.184.215.14")
    )

    def respond(request):
        requests.append(request)
        return (
            httpx.Response(503)
            if request.method == "GET"
            else httpx.Response(
                200, stream=httpx.ByteStream(b'{"access_token":"fixture"}')
            )
        )

    client = httpx.Client
    monkeypatch.setattr(
        "backend.integrations.http.httpx.Client",
        lambda **kwargs: client(transport=httpx.MockTransport(respond), **kwargs),
    )
    url = "https://api.example.test/path"
    origins = ["https://api.example.test"]
    assert request_http(
        HttpConfig(url=url, method="GET"),
        None,
        url,
        origins,
        monotonic() + 5,
        status_only=True,
    ) == {"status": 503}
    assert request_http(
        HttpConfig(url=url, method="POST"),
        None,
        url,
        origins,
        monotonic() + 5,
        form={"refresh_token": "test+/="},
    )["body"] == {"access_token": "fixture"}
    assert requests[-1].content == b"refresh_token=test%2B%2F%3D"
    assert requests[-1].headers["content-type"] == "application/x-www-form-urlencoded"
    with pytest.raises(NodeError, match="not allowed"):
        request_http(
            HttpConfig(url=url, method="POST"),
            None,
            url,
            [],
            monotonic() + 5,
            form={"refresh_token": "test"},
        )
    assert len(requests) == 2
