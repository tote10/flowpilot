import re
import smtplib
import ssl
from email.message import EmailMessage
from time import monotonic
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import Field, ValidationError

from backend.engine.executor import NodeError
from backend.integrations.sdk import Connector, ConnectorContext
from backend.integrations.tabular import MAX_BYTES
from backend.schemas.security import Email
from backend.schemas.workflows import HttpConfig, StrictModel


class Message(StrictModel):
    text: str = Field(min_length=1, max_length=4000)


class DiscordMessage(Message):
    text: str = Field(min_length=1, max_length=2000)


class TelegramMessage(Message):
    chat_id: str = Field(pattern=r"^-?[0-9]{1,20}$|^@[a-zA-Z0-9_]{5,32}$")


class MailAttachment(StrictModel):
    file_id: UUID
    filename: str = Field(
        min_length=1, max_length=120, pattern=r"^[^\x00-\x1f\x7f/\\]+$"
    )


class MailMessage(Message):
    sender: Email
    recipient: Email
    subject: str = Field(min_length=1, max_length=160, pattern=r"^[^\r\n]+$")
    attachments: list[MailAttachment] = Field(default_factory=list, max_length=3)


class MailAuth(StrictModel):
    username: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=1024)


class Delivery(StrictModel):
    accepted: bool


def post(context: ConnectorContext, url: str, payload: dict) -> Delivery:
    if context.http is None:
        raise NodeError("HTTP connector transport is unavailable")
    context.http(HttpConfig(url=url, method="POST"), payload, url)
    return Delivery(accepted=True)


def webhook_url(secret: str | None, host: str, pattern: str) -> str:
    try:
        parsed = urlsplit(secret or "")
    except ValueError:
        raise NodeError("Invalid messaging credential") from None
    if (
        parsed.scheme != "https"
        or parsed.netloc != host
        or parsed.query
        or parsed.fragment
        or re.fullmatch(pattern, parsed.path) is None
    ):
        raise NodeError("Invalid messaging credential")
    assert secret is not None
    return secret


def slack(data: Message, context: ConnectorContext) -> Delivery:
    url = webhook_url(
        context.secret,
        "hooks.slack.com",
        r"/services/[a-zA-Z0-9_-]+/[a-zA-Z0-9_-]+/[a-zA-Z0-9_-]+",
    )
    return post(context, url, {"text": data.text})


def discord(data: DiscordMessage, context: ConnectorContext) -> Delivery:
    url = webhook_url(
        context.secret,
        "discord.com",
        r"/api/(?:v[0-9]+/)?webhooks/[0-9]+/[a-zA-Z0-9_-]+",
    )
    return post(context, url, {"content": data.text, "allowed_mentions": {"parse": []}})


def telegram(data: TelegramMessage, context: ConnectorContext) -> Delivery:
    secret = context.secret or ""
    if re.fullmatch(r"[0-9]{1,20}:[a-zA-Z0-9_-]{20,100}", secret) is None:
        raise NodeError("Invalid messaging credential")
    url = f"https://api.telegram.org/bot{secret}/sendMessage"
    return post(context, url, {"chat_id": data.chat_id, "text": data.text})


def smtp_send(data: MailMessage, context: ConnectorContext) -> Delivery:
    if not context.smtp_host:
        raise NodeError("Installation SMTP relay is not configured")
    try:
        auth = MailAuth.model_validate_json(context.secret or "")
    except ValidationError:
        raise NodeError("Invalid SMTP credential") from None
    message = EmailMessage()
    message["From"] = data.sender
    message["To"] = data.recipient
    message["Subject"] = data.subject
    message.set_content(data.text)
    total = 0
    for attachment in data.attachments:
        if context.read_file is None:
            raise NodeError("Workspace file access is unavailable")
        content = context.read_file(attachment.file_id)
        total += len(content)
        if total > MAX_BYTES:
            raise NodeError("Email attachments exceed 128 KiB in total")
        message.add_attachment(
            content,
            maintype="application",
            subtype="octet-stream",
            filename=attachment.filename,
        )
    timeout = min(5, context.deadline - monotonic())
    if timeout <= 0:
        raise NodeError("Execution time limit exceeded")
    try:
        with smtplib.SMTP_SSL(
            context.smtp_host,
            context.smtp_port,
            timeout=timeout,
            context=ssl.create_default_context(),
        ) as smtp:
            smtp.login(auth.username, auth.password)
            smtp.send_message(message)
    except smtplib.SMTPResponseException as exc:
        raise NodeError(
            "SMTP relay refused the request", retryable=400 <= exc.smtp_code < 500
        ) from None
    except (OSError, smtplib.SMTPException):
        raise NodeError("SMTP delivery could not be confirmed") from None
    return Delivery(accepted=True)


MESSAGING = {
    "slack.send": Connector(Message, Delivery, slack, "slack_webhook"),
    "discord.send": Connector(DiscordMessage, Delivery, discord, "discord_webhook"),
    "telegram.send": Connector(TelegramMessage, Delivery, telegram, "telegram_bot"),
    "smtp.send": Connector(MailMessage, Delivery, smtp_send, "smtp_login"),
}
