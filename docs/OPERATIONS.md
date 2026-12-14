# Self-hosting FlowPilot

See [backend completion](BACKEND_COMPLETION.md#files-and-document-processing) for file storage, upload limits, and temporary storage sizing. The database backup includes the file and file chunk tables.

The production Compose configuration runs PostgreSQL, Redis, Alembic, FastAPI, Celery, the scheduler, Next.js, and Caddy. Only the proxy publishes ports. The API, worker, and frontend run as unprivileged users. Use a dedicated server and set DNS to it before requesting public TLS. For localhost, Caddy uses its internal CA. Add that CA to the client trust store when using localhost.

## Install

1. Install Docker Engine and the Docker Compose plugin. Run the commands from the repository root. Set `FLOWPILOT_DOMAIN` to your DNS hostname and `FLOWPILOT_ORIGIN` to the corresponding HTTPS origin. For local use both default to localhost. If the default proxy subnet overlaps an existing network, configure `FLOWPILOT_PROXY_SUBNET`, a dynamic `FLOWPILOT_APP_IP_RANGE` inside that subnet, and a static `FLOWPILOT_PROXY_IP` outside the dynamic range. FastAPI trusts forwarding headers from that proxy address only. If your host user differs from UID/GID 1000, export `FLOWPILOT_UID=$(id -u)` and `FLOWPILOT_GID=$(id -g)` so backend containers can read the mounted files.
2. Generate installation secrets once. Save a protected copy of the credential key separately from the database. The key is required to decrypt stored credentials and signed webhook secrets after restoring a backup.

   ```sh
   umask 077
   mkdir -p deploy/secrets
   test ! -e deploy/secrets/postgres_password && openssl rand -hex 32 > deploy/secrets/postgres_password
   test ! -e deploy/secrets/bootstrap_token && openssl rand -hex 32 > deploy/secrets/bootstrap_token
   test ! -e deploy/secrets/credential_key && python3 -c 'import secrets; print(secrets.token_urlsafe(32) + "=")' > deploy/secrets/credential_key
   test ! -e deploy/secrets/metrics_token && openssl rand -hex 32 > deploy/secrets/metrics_token
   test -e deploy/secrets/smtp_password || touch deploy/secrets/smtp_password
   ```

3. If email recovery is needed, configure `SMTP_HOST`, `SMTP_PORT`, `SMTP_TLS_MODE`, and `SMTP_SENDER`. Use `implicit` for implicit TLS or `starttls` for a relay that requires STARTTLS. For an authenticated relay, provide `SMTP_USERNAME` and write its password into the SMTP secret file using a secure editor. See the [SMTP setup guide](SMTP.md) for workspace credentials and relay tests.
4. Validate and start the stack.

   ```sh
   docker compose -f compose.production.yaml config --quiet
   docker compose -f compose.production.yaml pull postgres
   docker compose -f compose.production.yaml build --pull --no-cache
   docker compose -f compose.production.yaml up --wait
   docker compose -f compose.production.yaml ps
   ```

5. Open the configured HTTPS origin. Choose **First-time setup** and use the value in `deploy/secrets/bootstrap_token` to create the first owner. Bootstrap adopts workflows already present in the migrated database. Create workspaces and share invitation URLs through a private channel.

### Install from approved release images

Use the checkout identified in the release manifest. Verify the archive checksum and manifest through the approved delivery channel. The manifest records the platform, Git revision, image IDs and the tags used by Compose. Include the OCR image and the `--profile ocr` flag only when the installation requires English OCR. Configure its endpoint and origin allowlists before starting the worker.

```sh
sha256sum -c flowpilot-images.tar.sha256
docker image load -i flowpilot-images.tar
docker compose -f compose.production.yaml -f compose.release.yaml config --quiet
docker compose -f compose.production.yaml -f compose.release.yaml config --images
docker compose -f compose.production.yaml -f compose.release.yaml up -d --no-build --pull never --wait
docker compose -f compose.production.yaml -f compose.release.yaml ps
```

Compare each loaded image ID with the manifest using `docker image inspect --format '{{.Id}}' IMAGE` before starting. The source build above uses locked application dependencies and resolves base images and Alpine security updates at build time. Record the resulting image IDs and platform. Reinstall or roll back using the same approved image set and matching database backup.

When upgrading from the local MVP, take a PostgreSQL backup, restore it into the new PostgreSQL instance while the new API and workers are stopped, then run migrations before opening the editor. The two Compose configurations use separate volumes. The protected migrations refuse downgrades that would discard tenant or version history. Roll back by restoring a pre-upgrade database backup together with its matching application revision and encryption material.

If an existing production stack predates the dynamic IP range setting, schedule downtime and recreate its Compose networks before starting the updated stack. Run `docker compose -f compose.production.yaml down` without volume-removal flags, then follow the start step above. The named volumes hold the database, Redis state, and Caddy certificates across the network change.

## Upgrade and roll back

Record the running image digests, Compose configuration, migration revision and matching encryption key. Rehearse the new release against a restored copy first. Confirm the new image set, disk headroom and a maintenance window. Stop ingress and Beat, let current runs finish, then stop the worker and API. Take and validate a fresh database backup before starting the new migration. Bring up the new release using the installation procedure and verify a signed webhook, schedule, migration head, metrics and log output before reopening ingress. Review any queued or interrupted run for downstream side effects before replaying it.

If the new release must be rolled back, keep ingress and execution services stopped. Restore the pre-upgrade archive into a separate empty database with the matching credential key and start the previously recorded image set against that database. Verify login, history, credential decryption and queue state before resuming dispatch. Preserve the failed deployment's data until operators approve recovery or data reconciliation.

## Check an installation

Inspect service status and the proxy, API, worker, and Beat logs. The live endpoint reports process availability. Readiness checks PostgreSQL and Redis. After startup, use the metrics token from the secret store as the bearer credential for `/api/v1/operations/metrics`. Confirm `flowpilot_dispatch_up 1` and submit a workflow that reaches `succeeded` to verify that Beat and the worker are processing jobs. Alert when the dispatch gauge stays at zero for 30 seconds or when the queued execution count grows.

Run the visual example from the builder, verify its successful execution, and test a webhook and scheduled run. The deployment has a private data network. Enable only the outbound origins needed by approved integration nodes. Use firewall or proxy egress controls where required by the installation. Treat SQL backups and workflow outputs as customer data.

Scrape `/api/v1/operations/metrics` over the trusted HTTPS origin using the installation metrics token from a file or the monitor's secret store. For Prometheus, set `scheme: https`, `metrics_path: /api/v1/operations/metrics`, a 10-second scrape interval, and `authorization.credentials_file` to a protected bearer-token file. Include separate operator alerts for scrape failure (`up == 0`), absent dispatch (`flowpilot_dispatch_up == 0` for 30 seconds), and an execution queue above the installation's normal range. The worker refreshes the dispatch heartbeat for 30 seconds, so a missed-heartbeat alert includes that expiry in its detection time. Check API liveness and readiness separately. Collect JSON backend application logs and Celery worker/Beat logs through the local container runtime. Keep URLs containing credentials and workflow payloads out of monitoring notifications.

The production Compose worker defaults to two prefork slots. Set `FLOWPILOT_WORKER_CONCURRENCY` to a tested positive integer when CPU, memory, database and provider quotas permit it. `WORKSPACE_CONCURRENCY` separately limits running jobs for each workspace. Keep one Beat instance per installation.

## Back up and restore

Take a database dump from the running PostgreSQL container. Write it to storage accessible only to the operator and copy it off-host. Also back up the credential key, Compose configuration, and any operator-supplied SMTP settings separately.

```sh
umask 077
docker compose -f compose.production.yaml exec -T postgres pg_dump -U flowpilot -d flowpilot --format=custom > flowpilot.dump
docker compose -f compose.production.yaml exec -T postgres pg_restore --list < flowpilot.dump
```

Rehearse with an empty PostgreSQL database and fresh Redis volume in a separate installation of the same application revision. Give it its own Compose project, proxy ports and subnet. Keep the API, scheduler, and workers stopped until the database and matching credential key are in place. Transfer the dump over an authenticated channel. If the source database contains grants to custom PostgreSQL roles, provision those roles on the target before restoring. A per-database dump preserves grants but does not include cluster-wide roles.

```sh
docker compose -f compose.production.yaml up -d --wait postgres redis
docker compose -f compose.production.yaml exec -T postgres \
  pg_restore --exit-on-error --single-transaction --no-owner -U flowpilot -d flowpilot < flowpilot.dump
docker compose -f compose.production.yaml run --rm --no-deps migrate
```

Start the API and proxy with workers and Beat still stopped. Verify workspace membership, representative workflow history, and grants on connector data. PostgreSQL persists accepted runs, so starting workers can dispatch runs already queued in the backup. Review the queue and check external systems for side effects from runs that were in progress before replaying them. Treat a restored database and its matching key as a pair.

PostgreSQL backups include workspace file bytes. Apply the customer's encryption and retention policy to the archive and test a representative file download after restoration. See [business workflows and files](PRODUCT_FUNCTIONALITY.md) for file lifecycle limits and the optional private OCR service.

## Rotate the installation encryption key

Schedule downtime. Generate a new key in a private file and retain a protected backup of the current key until the rotation and restore checks are complete. Stop the proxy first to prevent new traffic, then stop Beat, the worker and the API. Back up the database before rotation. Run these commands from the installation directory.

```sh
umask 077
test ! -e deploy/secrets/credential_key.next || exit 1
python3 -c 'import secrets; print(secrets.token_urlsafe(32) + "=")' > deploy/secrets/credential_key.next
docker compose -f compose.production.yaml stop proxy beat worker api
docker compose -f compose.production.yaml run --rm --no-deps \
  -v "$PWD/deploy/secrets/credential_key.next:/tmp/replacement-key:ro" \
  api python -m backend.services.credential_rotation /tmp/replacement-key
```

After the command succeeds, install the new file as `deploy/secrets/credential_key` and recreate API, worker and Beat containers so Compose mounts the new file. Start the proxy and verify a credential-backed run and a signed webhook. If the database commit succeeded and the file replacement was interrupted, rerun with the same two key files before starting services. If verification fails, keep services stopped while you investigate or restore the pre-rotation dump and its matching key. If the previous key may have been exposed, also rotate the upstream credentials and signing secrets.

See [the product completion tracker](PRODUCT_COMPLETION.md) for the latest installation, certificate, and restore verification results.
