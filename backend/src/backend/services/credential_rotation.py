"""Rotate the installation encryption key while application services are stopped."""

import argparse
from pathlib import Path

from cryptography.exceptions import InvalidTag
from pydantic import SecretStr, ValidationError
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from backend.core.config import Settings
from backend.core.security import credential_context, decrypt, encrypt, webhook_context
from backend.db.session import create_database_engine
from backend.models.security import Credential
from backend.models.workflows import Workflow


def reencrypt(
    ciphertext: bytes, current_key: bytes, new_key: bytes, associated: bytes
) -> bytes:
    try:
        plaintext = decrypt(ciphertext, current_key, associated)
    except InvalidTag:
        # The database commit may have succeeded before the key file was replaced.
        decrypt(ciphertext, new_key, associated)
        return ciphertext
    return encrypt(plaintext, new_key, associated)


def rotate(db: Session, current_key: bytes, new_key: bytes) -> tuple[int, int]:
    credentials = 0
    webhooks = 0
    for credential in db.scalars(select(Credential).execution_options(yield_per=250)):
        credential.ciphertext = reencrypt(
            credential.ciphertext,
            current_key,
            new_key,
            credential_context(credential.workspace_id, credential.id, credential.kind),
        )
        credentials += 1
    for workflow in db.scalars(
        select(Workflow)
        .where(Workflow.webhook_signing_secret.is_not(None))
        .execution_options(yield_per=250)
    ):
        secret = workflow.webhook_signing_secret
        assert secret is not None
        workflow.webhook_signing_secret = reencrypt(
            secret,
            current_key,
            new_key,
            webhook_context(workflow.workspace_id, workflow.id),
        )
        webhooks += 1
    return credentials, webhooks


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replacement_key_file", type=Path)
    args = parser.parse_args()
    try:
        settings = Settings()
        replacement = Settings.check_credential_key(
            SecretStr(args.replacement_key_file.read_text(encoding="ascii").strip())
        )
    except (OSError, ValueError, ValidationError):
        parser.exit(1, "Could not read valid installation and replacement settings.\n")
    current_key = settings.credential_key_bytes
    new_key = settings.model_copy(
        update={"credential_key": replacement}
    ).credential_key_bytes
    if current_key is None or new_key is None or current_key == new_key:
        parser.exit(1, "Rotation requires two distinct encryption keys.\n")
    engine = create_database_engine(settings)
    try:
        with Session(engine) as db, db.begin():
            db.execute(
                text("LOCK TABLE workflows, workspace_credentials IN EXCLUSIVE MODE")
            )
            credentials, webhooks = rotate(db, current_key, new_key)
    except InvalidTag:
        parser.exit(
            1, "Ciphertext could not be authenticated. Rotation was rolled back.\n"
        )
    finally:
        engine.dispose()
    print(
        f"Verified under replacement key: {credentials} credentials, {webhooks} signed webhooks."
    )


if __name__ == "__main__":
    main()
