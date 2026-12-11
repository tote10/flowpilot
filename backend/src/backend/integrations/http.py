import ipaddress
import json
import socket
from collections.abc import Collection
from time import monotonic
from typing import BinaryIO
from urllib.parse import urlencode

import httpx
from pydantic import JsonValue

from backend.engine.executor import NodeError
from backend.schemas.workflows import HttpConfig

MAX_RESPONSE_BYTES = 256 * 1024


def request_http(
    config: HttpConfig,
    body: JsonValue,
    url: str,
    origins: Collection[str],
    deadline: float,
    private_origins: Collection[str] = (),
    bearer_token: str | None = None,
    *,
    form: dict[str, str] | None = None,
    status_only: bool = False,
    binary: BinaryIO | None = None,
) -> JsonValue:
    try:
        target = httpx.URL(url)
    except (httpx.InvalidURL, ValueError):
        raise NodeError("Invalid HTTP URL") from None
    origin = str(target.copy_with(path="/", query=None, fragment=None)).removesuffix(
        "/"
    )
    if (
        target.scheme not in {"http", "https"}
        or target.userinfo
        or origin not in origins
    ):
        raise NodeError("HTTP origin is not allowed")

    host = target.raw_host.decode("ascii")
    address = resolve_destination(
        host,
        target.port or (443 if target.scheme == "https" else 80),
        origin in private_origins,
    )
    pinned_target = target.copy_with(host=address)
    timeout = min(25 if binary is not None else 5, deadline - monotonic())
    if timeout <= 0:
        raise NodeError("Execution time limit exceeded")
    headers = {"Accept-Encoding": "identity", "Host": target.netloc.decode("ascii")}
    if bearer_token is not None:
        headers["Authorization"] = f"Bearer {bearer_token}"
    request_body = body if config.method != "GET" else None
    content = None
    if config.method != "GET" and body is None and "body" in config.model_fields_set:
        headers["Content-Type"] = "application/json"
        content = b"null"
    if form is not None:
        if config.method != "POST" or body is not None:
            raise NodeError("Form transport requires a POST request")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        content = urlencode(form).encode("ascii")
    if binary is not None:
        if config.method != "POST" or body is not None or form is not None:
            raise NodeError("Binary transport requires a POST request")
        headers["Content-Type"] = "application/octet-stream"
        headers["Content-Length"] = str(binary.seek(0, 2))
        binary.seek(0)
        content = iter(lambda: binary.read(256 * 1024), b"")
    try:
        with (
            httpx.Client(
                timeout=timeout, follow_redirects=False, trust_env=False
            ) as client,
            client.stream(
                config.method,
                pinned_target,
                extensions={"sni_hostname": host},
                json=request_body,
                content=content,
                headers=headers,
            ) as response,
        ):
            status = response.status_code
            if status_only:
                return {"status": status}
            if not 200 <= status < 300:
                raise NodeError(
                    f"HTTP returned status {status}",
                    retryable=status in {408, 429} or status >= 500,
                )
            encoding = response.headers.get("content-encoding", "identity")
            if encoding.lower().strip() != "identity":
                raise NodeError("Compressed HTTP responses are not supported")
            data = bytearray()
            for chunk in response.iter_raw(chunk_size=8192):
                if monotonic() >= deadline:
                    raise NodeError("Execution time limit exceeded")
                if len(data) + len(chunk) > MAX_RESPONSE_BYTES:
                    raise NodeError("HTTP response exceeded 256 KiB")
                data.extend(chunk)
            text = data.decode(response.encoding or "utf-8", errors="replace")
            return {"status": status, "body": parse_response(text)}
    except httpx.TransportError:
        raise NodeError("HTTP connection or transfer failed", retryable=True) from None


def resolve_destination(host: str, port: int, allow_private: bool) -> str:
    try:
        records = socket.getaddrinfo(
            host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP
        )
    except OSError:
        raise NodeError(
            "HTTP destination could not be resolved", retryable=True
        ) from None
    approved = []
    for _family, _type, _protocol, _name, address in records:
        ip = ipaddress.ip_address(address[0])
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        if (
            ip.is_link_local
            or ip.is_unspecified
            or ip.is_multicast
            or ip.is_reserved
            or not (
                ip.is_global or (allow_private and (ip.is_private or ip.is_loopback))
            )
        ):
            raise NodeError("HTTP destination is not permitted by the network policy")
        approved.append(str(ip))
    if not approved:
        raise NodeError("HTTP destination could not be resolved", retryable=True)
    return approved[0]


def parse_response(text: str) -> JsonValue:
    def invalid_constant(value: str) -> None:
        raise ValueError(value)

    if not text:
        return None
    try:
        return json.loads(text, parse_constant=invalid_constant)
    except (ValueError, RecursionError):
        return text
