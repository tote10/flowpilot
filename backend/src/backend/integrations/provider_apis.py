import re
from urllib.parse import quote, urlsplit

from pydantic import Field, JsonValue, ValidationError

from backend.engine.executor import NodeError
from backend.integrations.sdk import Connector, ConnectorContext
from backend.schemas.workflows import HttpConfig, StrictModel


class SheetRead(StrictModel):
    spreadsheet_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{10,160}$")
    cell_range: str = Field(min_length=1, max_length=180)


class SheetAppend(SheetRead):
    rows: list[list[str | int | float | bool | None]] = Field(
        min_length=1, max_length=100
    )


class SheetValues(StrictModel):
    rows: list[list[JsonValue]]


class SheetAppendResult(StrictModel):
    updated_rows: int


class Prompt(StrictModel):
    model: str = Field(min_length=1, max_length=120)
    prompt: str = Field(min_length=1, max_length=16000)
    max_tokens: int = Field(default=256, ge=1, le=2048)


class Completion(StrictModel):
    text: str


class AIAuth(StrictModel):
    origin: str = Field(min_length=1, max_length=300)
    path: str = Field(
        default="/v1/chat/completions", pattern=r"^/[a-zA-Z0-9_./-]{1,120}$"
    )
    api_key: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_.+/=:-]{1,2048}$")


def bearer(
    context: ConnectorContext,
    method: str,
    url: str,
    data: JsonValue,
    secret: str | None,
) -> dict:
    if context.authorized_http is None:
        raise NodeError("Authorized HTTP transport is unavailable")
    response = context.authorized_http(
        HttpConfig(url=url, method=method), data, url, secret
    )
    if not isinstance(response, dict) or not isinstance(response.get("body"), dict):
        raise NodeError("Provider returned an unexpected response")
    return response["body"]


class GoogleRefresh(StrictModel):
    client_id: str = Field(pattern=r"^[a-zA-Z0-9_.-]{1,256}$")
    client_secret: str = Field(pattern=r"^[a-zA-Z0-9_.+/-]{1,1024}$")
    refresh_token: str = Field(pattern=r"^[a-zA-Z0-9_.+/=:-]{1,4096}$")


def google_secret(context: ConnectorContext) -> str:
    secret = context.secret or ""
    if re.fullmatch(r"[a-zA-Z0-9_.+/=:-]{1,4096}", secret) is not None:
        return secret
    try:
        refresh = GoogleRefresh.model_validate_json(secret)
    except ValidationError:
        raise NodeError("Invalid Google access token or refresh credential") from None
    if context.form_http is None:
        raise NodeError("Google token refresh transport is unavailable")
    try:
        response = context.form_http(
            "https://oauth2.googleapis.com/token",
            {"grant_type": "refresh_token", **refresh.model_dump()},
        )
    except NodeError as exc:
        raise NodeError(
            "Google access token refresh failed", retryable=exc.retryable
        ) from None
    body = response.get("body") if isinstance(response, dict) else None
    token = body.get("access_token") if isinstance(body, dict) else None
    if (
        not isinstance(token, str)
        or re.fullmatch(r"[a-zA-Z0-9_.+/=:-]{1,4096}", token) is None
    ):
        raise NodeError("Google returned an invalid access token")
    return token


def sheet_url(config: SheetRead) -> str:
    escaped = quote(config.cell_range, safe="")
    return f"https://sheets.googleapis.com/v4/spreadsheets/{config.spreadsheet_id}/values/{escaped}"


def sheet_read(data: SheetRead, context: ConnectorContext) -> SheetValues:
    body = bearer(context, "GET", sheet_url(data), None, google_secret(context))
    try:
        return SheetValues(rows=body.get("values", []))
    except ValidationError:
        raise NodeError("Google Sheets returned invalid values") from None


def sheet_append(data: SheetAppend, context: ConnectorContext) -> SheetAppendResult:
    if any(len(row) > 50 for row in data.rows):
        raise NodeError("Google Sheets append supports at most 50 columns")
    url = f"{sheet_url(data)}:append?valueInputOption=RAW"
    body = bearer(context, "POST", url, {"values": data.rows}, google_secret(context))
    updates = body.get("updates")
    if not isinstance(updates, dict) or type(updates.get("updatedRows")) is not int:
        raise NodeError("Google Sheets returned an invalid update result")
    return SheetAppendResult(updated_rows=updates["updatedRows"])


def ai_complete(data: Prompt, context: ConnectorContext) -> Completion:
    try:
        auth = AIAuth.model_validate_json(context.secret or "")
        parsed = urlsplit(auth.origin)
        if (
            parsed.scheme not in {"https", "http"}
            or not parsed.hostname
            or parsed.username is not None
            or auth.origin != f"{parsed.scheme}://{parsed.netloc}"
            or ".." in auth.path.split("/")
            or "//" in auth.path
        ):
            raise ValueError
    except (ValueError, ValidationError):
        raise NodeError("Invalid AI provider configuration") from None
    if auth.api_key is not None and parsed.scheme != "https":
        raise NodeError("AI provider keys require HTTPS")
    body = bearer(
        context,
        "POST",
        auth.origin + auth.path,
        {
            "model": data.model,
            "messages": [{"role": "user", "content": data.prompt}],
            "max_tokens": data.max_tokens,
        },
        auth.api_key,
    )
    try:
        text = body["choices"][0]["message"]["content"]
        if not isinstance(text, str):
            raise TypeError
    except (KeyError, TypeError, IndexError, ValueError):
        raise NodeError("AI provider returned an unsupported completion") from None
    if auth.api_key:
        text = text.replace(auth.api_key, "[redacted]")
    return Completion(text=text)


class Endpoint(StrictModel):
    url: str = Field(min_length=1, max_length=2048)


class EndpointStatus(StrictModel):
    status: int
    healthy: bool


def check_endpoint(data: Endpoint, context: ConnectorContext) -> EndpointStatus:
    if context.probe_http is None:
        raise NodeError("HTTP monitoring transport is unavailable")
    response = context.probe_http(data.url)
    status = response.get("status") if isinstance(response, dict) else None
    if type(status) is not int or not 100 <= status <= 599:
        raise NodeError("HTTP endpoint returned an invalid status")
    return EndpointStatus(status=status, healthy=200 <= status < 300)


PROVIDER_APIS = {
    "http.check": Connector(Endpoint, EndpointStatus, check_endpoint),
    "google_sheets.read": Connector(
        SheetRead, SheetValues, sheet_read, "google_sheets_oauth"
    ),
    "google_sheets.append": Connector(
        SheetAppend, SheetAppendResult, sheet_append, "google_sheets_oauth"
    ),
    "ai.complete": Connector(Prompt, Completion, ai_complete, "openai_compatible"),
}
