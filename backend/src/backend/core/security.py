import hashlib
import secrets
from datetime import UTC, datetime
from uuid import UUID

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def token() -> str:
    return secrets.token_urlsafe(32)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def password_hash(password: str, salt: bytes | None = None) -> str:
    salt = secrets.token_bytes(16) if salt is None else salt
    result = hashlib.scrypt(
        password.encode(), salt=salt, n=2**17, r=8, p=1, maxmem=192 * 1024**2, dklen=32
    )
    return f"scrypt-v1${salt.hex()}${result.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    salt = bytes.fromhex(stored.split("$")[1]) if stored is not None else bytes(16)
    candidate = password_hash(password, salt)
    return secrets.compare_digest(candidate, stored or "")


def expired(value: datetime) -> bool:
    return (
        value.replace(tzinfo=UTC) <= datetime.now(UTC)
        if value.tzinfo is None
        else value <= datetime.now(UTC)
    )


def encrypt(value: bytes, key: bytes, associate: bytes) -> bytes:
    nonce = secrets.token_bytes(12)
    return nonce + AESGCM(key).encrypt(nonce, value, associate)


def decrypt(value: bytes, key: bytes, associate: bytes) -> bytes:
    return AESGCM(key).decrypt(value[:12], value[12:], associate)


def credential_context(workspace_id: UUID, credential_id: UUID, kind: str) -> bytes:
    return f"{workspace_id}:{credential_id}:{kind}".encode()


def webhook_context(workspace_id: UUID, workflow_id: UUID) -> bytes:
    return f"webhook:{workspace_id}:{workflow_id}".encode()
