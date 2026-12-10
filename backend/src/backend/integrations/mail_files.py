from email import policy
from email.errors import MessageError
from email.message import EmailMessage
from email.parser import BytesParser
from pathlib import PurePath
from time import monotonic

from backend.engine.executor import NodeError
from backend.integrations.sdk import Connector, ConnectorContext, StoredArtifact
from backend.integrations.tabular import ReadTable, read_bytes
from backend.schemas.workflows import StrictModel

ATTACHMENT_EXTENSIONS = {".csv", ".xlsx", ".pdf"}


class ParsedMail(StrictModel):
    subject: str
    sender: str
    text: str
    attachments: list[StoredArtifact]
    skipped_attachments: int


def extract_mail(data: ReadTable, context: ConnectorContext) -> ParsedMail:
    raw = read_bytes(data, context)
    try:
        message = BytesParser(policy=policy.default).parsebytes(raw)
        pending: list[tuple[EmailMessage, int]] = [(message, 0)]
        attachments: list[tuple[str, bytes]] = []
        texts: list[str] = []
        skipped = 0
        count = 0
        while pending:
            part, depth = pending.pop()
            count += 1
            if depth > 8 or count > 32 or monotonic() >= context.deadline:
                raise NodeError("Email exceeded its processing limit")
            if part.defects:
                raise NodeError("Email MIME structure is invalid")
            filename = part.get_filename()
            if filename is not None or part.get_content_disposition() == "attachment":
                if (
                    filename is None
                    or PurePath(filename).suffix.lower() not in ATTACHMENT_EXTENSIONS
                    or part.is_multipart()
                ):
                    skipped += 1
                    continue
                content = part.get_payload(decode=True)
                if part.defects or not isinstance(content, bytes) or not content:
                    raise NodeError("Email attachment is invalid")
                if len(attachments) >= 8:
                    raise NodeError("Email has more than eight supported attachments")
                attachments.append((filename, content))
            elif part.get_content_maintype() == "multipart":
                pending.extend(
                    (child, depth + 1) for child in reversed(list(part.iter_parts()))
                )
            elif part.get_content_type() == "text/plain":
                content = part.get_content()
                if isinstance(content, str):
                    texts.append(content)
        subject = str(message.get("Subject", ""))[:512]
        sender = str(message.get("From", ""))[:512]
    except (MessageError, LookupError, ValueError, RecursionError, UnicodeError):
        raise NodeError("Email could not be parsed") from None

    files = []
    if attachments:
        if context.save_file is None:
            raise NodeError("Workspace file storage is unavailable")
        files = [context.save_file(name, content) for name, content in attachments]
    return ParsedMail(
        subject=subject,
        sender=sender,
        text="\n".join(texts)[:16000],
        attachments=files,
        skipped_attachments=skipped,
    )


MAIL_FILES = {"email.extract": Connector(ReadTable, ParsedMail, extract_mail)}
