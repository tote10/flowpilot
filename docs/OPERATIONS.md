# Self-hosting FlowPilot

The production Compose configuration runs PostgreSQL, Redis, Alembic, FastAPI, Celery, the scheduler, Next.js, and Caddy. Only the proxy publishes ports. The API, worker, and frontend run as unprivileged users. Use a dedicated server and set DNS to it before requesting public TLS. For localhost, Caddy uses its internal CA. Add that CA to the client trust store when using localhost.

## Install

1. Install Docker Engine and the Docker Compose plugin. Run the commands from the repository root. Set `FLOWPILOT_DOMAIN` to your DNS hostname and `FLOWPILOT_ORIGIN` to the corresponding HTTPS origin. For local use both default to localhost. If the default proxy subnet overlaps an existing network, configure `FLOWPILOT_PROXY_SUBNET` and a corresponding `FLOWPILOT_PROXY_IP`. FastAPI trusts forwarding headers from that proxy address only. If your host user differs from UID/GID 1000, export `FLOWPILOT_UID=$(id -u)` and `FLOWPILOT_GID=$(id -g)` so backend containers can read the mounted files.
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

3. If email recovery is needed, configure `SMTP_HOST`, `SMTP_PORT`, and `SMTP_SENDER` for an implicit TLS relay. For an authenticated relay, provide `SMTP_USERNAME` and write its password into the SMTP secret file using a secure editor.
4. Validate and start the stack.

   ```sh
   docker compose -f compose.production.yaml config --quiet
   docker compose -f compose.production.yaml up --build -d
   docker compose -f compose.production.yaml ps
   ```

5. Open the configured HTTPS origin. Choose **First-time setup** and use the value in `deploy/secrets/bootstrap_token` to create the first owner. Bootstrap adopts workflows already present in the migrated database. Create workspaces and share invitation URLs through a private channel.

When upgrading from the local MVP, take a PostgreSQL backup, restore it into the new PostgreSQL instance while the new API and workers are stopped, then run migrations before opening the editor. The two Compose configurations use separate volumes. The protected migrations refuse downgrades that would discard tenant or version history. Roll back by restoring a pre-upgrade database backup together with its matching application revision and encryption material.

## Check an installation

Inspect service status and the proxy, API, worker, and Beat logs. The live endpoint reports process availability. Readiness checks PostgreSQL and Redis. Alert when the authenticated metrics endpoint reports `flowpilot_dispatch_up 0` for 30 seconds or when the queued execution count grows. Supply the metrics token as an authorization bearer credential from the secret store. The endpoint exposes execution counts by status and dispatch liveness.

Run the visual example from the builder, verify its successful execution, and test a webhook and scheduled run. The deployment has a private data network. Enable only the outbound origins needed by approved integration nodes. Use firewall or proxy egress controls where required by the installation. Treat SQL backups and workflow outputs as customer data.

## Back up and restore

Take a database dump from the running PostgreSQL container. Write it to storage accessible only to the operator and copy it off-host. Also back up the credential key, Compose configuration, and any operator-supplied SMTP settings separately.

```sh
umask 077
docker compose -f compose.production.yaml exec -T postgres pg_dump -U flowpilot -d flowpilot --format=custom > flowpilot.dump
pg_restore --list flowpilot.dump
```

Rehearse restore into an empty PostgreSQL database on an isolated installation of the same application revision. Keep the API, scheduler, and workers stopped until the database and credential key are in place. Copy the dump to the restore host over an authenticated channel, then use `pg_restore --exit-on-error --no-owner -U flowpilot -d flowpilot` inside the PostgreSQL container. Verify workspace membership and representative workflow history before enabling triggers. PostgreSQL persists accepted runs. Check external systems for side effects from runs that were in progress at backup time before replaying them.

The configuration has passed Compose syntax validation. Image builds, a clean installation with this Compose file, certificate provisioning, and a full restore drill are tracked release checks.
