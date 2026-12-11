"""Connect only to the installation-configured relay with verified TLS."""

import smtplib
import ssl
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal

SMTPMode = Literal["implicit", "starttls"]


@contextmanager
def smtp_relay(
    host: str, port: int, mode: SMTPMode, timeout: float
) -> Iterator[smtplib.SMTP]:
    context = ssl.create_default_context()
    if mode == "starttls":
        with smtplib.SMTP(host, port, timeout=timeout) as relay:
            relay.ehlo()
            relay.starttls(context=context)
            relay.ehlo()
            yield relay
    else:
        with smtplib.SMTP_SSL(host, port, timeout=timeout, context=context) as relay:
            yield relay
