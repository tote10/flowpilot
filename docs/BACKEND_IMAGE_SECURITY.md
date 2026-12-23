# Backend image security review

The December 10 Trivy scan of the Debian 13 backend reported 47 high-severity package-to-advisory matches, covering 11 distinct advisory IDs. All 47 matches originated in the Python base image's Debian OS packages. The locked Python production dependencies are a separate advisory surface. Their hash-verified pip-audit run found no known advisories.

## Debian package inventory

| Source package | Installed binary packages and versions | Matches |
| --- | --- | ---: |
| util-linux | `libblkid1`, `liblastlog2-2`, `libmount1`, `libsmartcols1`, `libuuid1`, `mount` and `util-linux` at `2.41.5-0+deb13u1`. `bsdutils` at `1:2.41.5-0+deb13u1`. `login` at `1:4.16.0-2+really2.41.5-0+deb13u1` | 36 |
| acl | `libacl1` at `2.3.2-2+b1` | 1 |
| ncurses | `libncursesw6`, `libtinfo6`, `ncurses-base` and `ncurses-bin` at `6.5+20250216-2` | 4 |
| sqlite3 | `libsqlite3-0` at `3.46.1-7+deb13u2` | 3 |
| systemd | `libsystemd0` and `libudev1` at `257.13-1~deb13u1` | 2 |
| perl | `perl-base` at `5.40.1-6+deb13u1` | 1 |

Trivy correlates binaries with advisories against the source package. A match on a sibling binary does not establish that the affected function ships in that binary. The runtime review considered the documented prerequisites and application call paths.

| Advisory | Conditions and FlowPilot exposure | Fix outside Debian 13 |
| --- | --- | --- |
| [CVE-2026-76642](https://security-tracker.debian.org/tracker/CVE-2026-76642) | Privileged post-mount processing after an external helper fails. FlowPilot does not mount user-selected filesystems. The Compose API, worker, Beat and migration service are unprivileged with all capabilities dropped. | util-linux 2.42.3 upstream and Debian unstable |
| [CVE-2026-78408](https://security-tracker.debian.org/tracker/CVE-2026-78408) | A privileged operator must invoke affected namespace/cgroup tooling. The app has no such workflow operation or Docker socket mount. | util-linux 2.42.3 upstream. Debian tracker records 2.42.4-1 in unstable |
| [CVE-2026-78409](https://security-tracker.debian.org/tracker/CVE-2026-78409) | Requires an authorized subdirectory mount and affected kernel path resolution. No customer-controlled mount configuration is exposed. | util-linux 2.42.3 |
| [CVE-2026-78410](https://security-tracker.debian.org/tracker/CVE-2026-78410) | Requires a privileged bind-mount operation and control over its source path. Workflows accept data through configured connectors and cannot request mounts. | util-linux 2.42.3 |
| [CVE-2026-54369](https://security-tracker.debian.org/tracker/CVE-2026-54369) | A privileged caller must use affected pathname-based ACL functions on a path the attacker can influence. The application has no ACL management path. | acl 2.4.0 |
| [CVE-2025-69720](https://security-tracker.debian.org/tracker/CVE-2025-69720) | Requires processing crafted terminal data with the `infocmp` CLI. That executable was present on Debian. The application does not invoke it or expose terminal input. | Fixed in Debian unstable at 6.6+20251231-1 |
| [CVE-2026-119373](https://security-tracker.debian.org/tracker/CVE-2026-119373) | Requires affected SQLite FTS5 table content and a subsequent matching query. Production persistence and SQL workflows use PostgreSQL or MySQL. | SQLite 3.54.0 upstream. Debian unstable fix 3.54.1-1 |
| [CVE-2026-119374](https://security-tracker.debian.org/tracker/CVE-2026-119374) | Requires opening a corrupted FTS5 index and performing affected deletion operations. The file integrations do not open uploaded SQLite databases. | SQLite 3.54.0 upstream. Debian unstable fix 3.54.1-1 |
| [CVE-2026-119379](https://security-tracker.debian.org/tracker/CVE-2026-119379) | Requires applying an untrusted SQLite session changeset. The production API and connectors have no changeset import. | SQLite 3.54.0 upstream. Debian unstable fix 3.54.1-1 |
| [CVE-2026-16742](https://security-tracker.debian.org/tracker/CVE-2026-16742) | Requires a running systemd-homed service and a managed local account. The Debian image shipped two systemd libraries. Its image entry points start Uvicorn, Celery or Alembic. | systemd 258.10 or 261.2 on the fixed upstream branches |
| [CVE-2026-9538](https://security-tracker.debian.org/tracker/CVE-2026-9538) | Requires the Perl Archive::Tar parser to process attacker-supplied archive metadata. FlowPilot does not call Perl for file processing. Debian deferred its stable fix. | Archive::Tar 3.10. Debian unstable records Perl 5.42.3-1 |

Debian's tracker continued to list the installed Trixie versions as vulnerable. The historical image contained `mount`, `nsenter` and `infocmp`. Probes did not find `systemd-homed` or a loadable Archive::Tar module. The lower exposure of the standard deployment would not carry over if operators granted shell access, added host mounts or ran the backend privileged. Keep the original Debian image out of the new release manifest.

## Base selection

- The supported Debian stable base had already received the applicable signed security updates. Debian Bookworm avoids some of the util-linux findings but still has affected packages, including SQLite. Mixing packages from Debian testing or unstable would leave the stable support path. [Debian security tracker](https://security-tracker.debian.org/tracker/)
- Removing individual tools would leave source-package matches on linked libraries. A simulated purge failed dependency resolution, including `coreutils` on `libacl1`. Debian marks `ncurses-bin`, `perl-base` and `util-linux` essential in this image. A distroless runtime is an option for a separate compatibility exercise because the Python environment, migration entry point, native wheels, time zones and diagnostics would need to be requalified.
- The official Python 3.12 Alpine trial used the existing lockfile and passed the high/critical OS scan without exclusions. The release Dockerfile keeps the build tool, its caches and the editable source tree in the builder. It copies the installed production environment and migrations into an Alpine runtime with signed package updates, timezone data and a non-root user. The PostgreSQL data format and migration revisions remain the same.

Use the scan and runtime results for the exact final image digest in the release report. Record each platform separately before distributing multi-architecture images.

## Python dependency advisory follow-up — December 23, 2026

The earlier clean Python dependency result is superseded by the current lockfile review. The backend lock now resolves **pypdf 7.4.2**, above the 7.2.0 upstream fix for [CVE-2026-150312](https://osv.dev/vulnerability/CVE-2026-150312). The backend CI audit checks the resolved, hash-locked production dependency set.

The same audit reports **Pillow 13.0.0** for [CVE-2026-137940](https://osv.dev/vulnerability/CVE-2026-137940). As of this review, the upstream Pillow release notes list 13.1.0 as unreleased, so there is no published fixed PyPI version to lock. The advisory concerns an integer overflow in ImageMath integer division/modulo for the specific `INT32_MIN / -1` case, requiring a local ImageMath operation against a crafted image. FlowPilot does not expose ImageMath as a workflow operation. The CI audit temporarily excludes only this exact advisory ID; every other dependency advisory remains blocking.

This is a tracked, temporary exception—not a clean audit or a declaration that the dependency is patched. Re-run the full audit after Pillow publishes a fixed release, remove the `--ignore-vuln CVE-2026-137940` exception, update the lock, and retain the resulting report with the release artifacts. Do not ship an image with a claim of zero Python advisories while this exception remains.
