from datetime import UTC, datetime
from uuid import uuid4

import pytest
from cryptography.exceptions import InvalidTag
from sqlalchemy.orm import Session

from backend.core.security import credential_context, decrypt, encrypt, webhook_context
from backend.models.security import INITIAL_WORKSPACE_ID, Credential
from backend.models.workflows import Workflow
from backend.services.credential_rotation import rotate

OLD_KEY = bytes(range(32))
NEW_KEY = bytes(reversed(range(32)))


@pytest.mark.parametrize("corrupt_webhook", [False, True])
def test_rotation_preserves_secrets_and_is_atomic(security_client, corrupt_webhook):
    _, engine = security_client
    credential_id, workflow_id = uuid4(), uuid4()
    credential_aad = credential_context(
        INITIAL_WORKSPACE_ID, credential_id, "smtp_login"
    )
    webhook_aad = webhook_context(INITIAL_WORKSPACE_ID, workflow_id)
    credential_secret = encrypt(b"example credential", OLD_KEY, credential_aad)
    webhook_secret = (
        bytes(32)
        if corrupt_webhook
        else encrypt(b"example token", OLD_KEY, webhook_aad)
    )
    now = datetime.now(UTC)
    with Session(engine) as db, db.begin():
        db.add(
            Credential(
                id=credential_id,
                workspace_id=INITIAL_WORKSPACE_ID,
                kind="smtp_login",
                name="Relay",
                ciphertext=credential_secret,
                updated_at=now,
            )
        )
        db.add(
            Workflow(
                id=workflow_id,
                workspace_id=INITIAL_WORKSPACE_ID,
                name="Webhook",
                definition={},
                created_at=now,
                updated_at=now,
                timeout_seconds=60,
                draft_version=1,
                webhook_signing_secret=webhook_secret,
            )
        )

    if corrupt_webhook:
        with pytest.raises(InvalidTag), Session(engine) as db, db.begin():
            rotate(db, OLD_KEY, NEW_KEY)
        with Session(engine) as db:
            assert db.get(Credential, credential_id).ciphertext == credential_secret
            assert (
                db.get(Workflow, workflow_id).webhook_signing_secret == webhook_secret
            )
        return

    for _ in range(2):
        with Session(engine) as db, db.begin():
            assert rotate(db, OLD_KEY, NEW_KEY) == (1, 1)
        with Session(engine) as db:
            credential = db.get(Credential, credential_id).ciphertext
            webhook = db.get(Workflow, workflow_id).webhook_signing_secret
            assert decrypt(credential, NEW_KEY, credential_aad) == b"example credential"
            assert decrypt(webhook, NEW_KEY, webhook_aad) == b"example token"
            with pytest.raises(InvalidTag):
                decrypt(credential, OLD_KEY, credential_aad)
