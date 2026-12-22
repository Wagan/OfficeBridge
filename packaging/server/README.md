# OfficeBridge Server 0.1.0 · rc3 · Ubuntu 24.04 LTS amd64

**Unsigned internal test candidate.** Use a disposable lab unless the owner explicitly approves a restricted host trial. The original unsigned 0.1.0 bundle rejects the manifest ID reported by Docker 29.10.2 on the trial host. This rc3 archive adds configurable upload deadlines to the rc2 image identity and initial permission fixes. Linux acceptance of rc3 is pending. The application version remains 0.1.0. Use the build label `am.magnetoring.officebridge.build=rc3` and the verified image digests to identify this candidate. Do not mix scripts from the checkout with an existing bundle. Do not attempt unattended updates. Obtain the expected SHA-256 independently from the author before unpacking or running any script. A checksum distributed with the same archive cannot authenticate its origin. Stable distribution requires the separate signed manifest and pinned signing identity.

Author: Vagan Sarukhanov
Company: Magnetoring LLC (Armenia)
Email: vagan@magnetoring.am

## Prerequisites and safeguards

- Start from a clean VM snapshot. Require a reviewed local Docker Engine, Compose v2 plugin, Python 3.12 standard library, curl, OpenSSL, coreutils and host Nginx. Use the local rootful Docker socket without UID remapping for this trial. Check the numeric UID/GID 10001 is available and the Docker project name `officebridge` and tag `officebridge-server:0.1.0-rc3` are unused. No account creation is needed. The container runs as 10001:10001 with a read-only root filesystem.
- Allow at least 2 vCPUs, 2 GB RAM and 10 GB of free system space plus data, images, migration space and backups. Allocate protected storage and a separate encrypted backup destination. Check paths, owners, mounts, available inodes, physical usage and free space. Never point the candidate at a source installation, previous test store or production files.
- Host mode shares the host network namespace. Only the HTTPS loopback listener is intended. Confirm port availability, existing sites, routes, DNS, WireGuard peers, forwarding, firewall rules and service reachability before and after each change. Stop if anything conflicts. Do not install or restart Docker, change global Nginx settings or modify host networking for this test. Never expose the Docker socket to the container.
- Perform the following steps from a trusted root shell in the isolated lab. Use a root-owned release directory. The scripts do not install dependencies, configure trust or change Nginx. Keep external writes closed until checks pass.

## Fresh installation

1. Compare the archive digest to the independent expected value. Inspect archive paths. Stop on mismatch, unexpected links, an existing target or any failed command. Extract into a fresh directory, then check every packaged file.

```sh
sha256sum OfficeBridge-Server-0.1.0-rc3-linux-amd64.tar.gz
tar -tzf OfficeBridge-Server-0.1.0-rc3-linux-amd64.tar.gz
install -d -m 0755 /opt/officebridge/releases
mkdir /opt/officebridge/releases/0.1.0-rc3
tar --no-same-owner -xzf OfficeBridge-Server-0.1.0-rc3-linux-amd64.tar.gz \
  --strip-components=1 -C /opt/officebridge/releases/0.1.0-rc3
cd /opt/officebridge/releases/0.1.0-rc3
sha256sum --strict -c SHA256SUMS
```

2. Only on a fresh machine, create isolated data and configuration directories. Ensure the backup path is on the intended encrypted volume before creating the private subdirectory. Do not change ownership of existing data. The installation ID binds the service to its data mount. Generate it once, retain it on upgrades and never reuse it for another instance.

```sh
umask 077
install -d -m 0700 /etc/officebridge /var/backups/officebridge
install -d -m 0700 -o 10001 -g 10001 /var/lib/officebridge
sed "s/^OFFICEBRIDGE_INSTANCE=$/OFFICEBRIDGE_INSTANCE=$(openssl rand -hex 16)/" \
  env.example > /etc/officebridge/server.env
```

The optional settings `OFFICEBRIDGE_UPLOAD_TIMEOUT=600` and `OFFICEBRIDGE_UPLOAD_IDLE_TIMEOUT=60` control total request body time and inactivity respectively. Use positive whole seconds (up to nine decimal digits). An existing rc2 environment without these keys uses the defaults. Recreate the service to apply changes. Keep the original environment for rollback because older management scripts reject extra keys. Keep Nginx body and proxy I/O timeouts above the idle interval (100 seconds in the template). An application timeout returns HTTP 408 with `error.upload_timeout`. Retry from the beginning.

Review `server.env` before proceeding. The original 0.1.0 archive contains an older 10 GiB example. Set the external quota to 5120 MiB before preflight. For later changes, check actual usage, backup capacity and free space, edit the external configuration and recreate the service after approval. Verify the effective limits via authenticated state. Use simple unquoted values without spaces, absolute local paths and disjoint directories. The operational profile uses `OFFICEBRIDGE_QUOTA_MB=5120` (5 GiB), `OFFICEBRIDGE_FILE_MB=128` (128 MiB), `OFFICEBRIDGE_PORT=18443` and `OFFICEBRIDGE_LANG=en`. Match any changes in the proxy template. Set `OB_RESERVE_MB` to a positive safety margin for each filesystem. It defaults to 1024 MiB. Keep credentials out of configuration and arguments.

3. The explicit `--internal` flag acknowledges the independently checked lab artifact. Preflight checks Compose configuration, internal file hashes and space. Install loads the local image and compares its ID. Initialize once at an interactive terminal. Supply a synthetic administrator name and a unique password of at least 12 characters. Password entry is hidden. In the corrected source the POSIX server sets umask 0077 before touching storage. Verify owner-only permissions on the lock, database, TLS key and installation marker after initialization. Existing files retain their original modes. Initialization exits without starting a listener. An incomplete first setup requires offline review. Preserve the incomplete tree, then use a new empty directory for a fresh attempt.

```sh
./manage.sh preflight --internal
./manage.sh install --internal
./manage.sh init --internal
sha256sum /var/lib/officebridge/localhost.crt
```

4. Compare the certificate file digest with the initialization output. Copy only the verified public certificate for Nginx. The backend key stays in the protected data directory. Start without prompts. Check the service, loopback listener and HTTPS. Stop and investigate if any check fails.

```sh
install -m 0644 /var/lib/officebridge/localhost.crt /etc/officebridge/backend.crt
./manage.sh start --internal
./manage.sh status --internal
ss -ltn
curl -q --noproxy '*' --fail --cacert /etc/officebridge/backend.crt https://127.0.0.1:18443/locales
```

5. Adapt `nginx.conf.example` as a separate site in the existing HTTP context. Replace both sample host references and configure the public certificate chain and protected private key. Use a dedicated hostname, never a path prefix. Preserve the original Host and verified backend TLS with SNI `localhost`. Check the generated backend certificate expiry before its one-year lifetime ends. Renew both trust endpoints under a reviewed maintenance procedure. Never turn verification off.
6. Have the host operator inspect the site diff, run `nginx -t` and approve a graceful reload only if all existing services remain safe. Verify through the public lab hostname with a trusted certificate. Check both roles, login, transfer and SHA-256 at 128 MiB and refusal at one byte over. Verify negative trust cases and service/VPN baselines. With a valid session or agent bearer token, `GET /api/compatibility` returns server version 0.1.0, minimum and maximum API generation 1 and schema version 1. Anonymous access is denied. No agent upgrade or mandatory client handshake is required for this server.

## Capacity, recovery and removal

- Quota includes active and trashed files, held and unclassified object bytes. Upload space is reserved before crediting replaced bytes. Startup checks all live and trashed references. Review `quarantine/` under the lock after stopping. The ceiling is 128 held items and the quota in held bytes. Preserve unknown files and `pending/` receipts. Back up the entire installation and validate references before any authorized relocation. Never purge to pass a capacity check. Restart and recheck usage after approved maintenance.
- Capacity checks group requests by filesystem. The data budget includes remaining quota growth, one upload, journal and database headroom, and a working copy. A new complete offline backup includes quarantine and configuration. Existing snapshots already consume free space. Image scratch uses a conservative estimate of four times the image archive size on the reported Docker root. Check separate containerd storage, external TLS files, logs, retention and any larger migration requirements independently. Refuse changes if space or filesystem accounting is uncertain.
- Pause the agent, drain requests and block writes. Run `./manage.sh backup --internal` from the installed bundle. This stops the service and leaves it stopped. The utility takes the data lock and verifies the cold copy against source hashes, SQLite integrity and referenced objects including trash. Keep `snapshot-*` directories on encrypted storage. The script does not encrypt files itself. Keep an independent protected copy of the snapshot, reviewed Nginx site, external keys, certificate chain, prior bundle and agent state. Never use `.incomplete-*` as a verified snapshot. Check the manifest again before recovery.
- Rehearse restore to new directories on a separate VM. Verify all paths, hashes and the instance ID before switching. Restore the complete data tree with owner 10001:10001, root-owned private configuration and matching public backend trust copy. Restore external site material independently. Check the original ID, correct settings, permissions and image ID. Start and verify the database, access, histories, hashes, recycle bin and a two-way exchange before reopening writes. Never replace just SQLite.
- Update and rollback are operator-initiated. No cross-version pair is certified by this candidate. For the original 0.1.0 trial, retain the original bundle, local image and offline snapshot. Do not rely on the original manager for rollback on a manifest-ID engine. Use the approved recovery procedure with the independently verified original image and original Compose file. Require a separately approved compatible release, format matrix, signature and independent rollback copy before switching. In a lab, run `./manage.sh update --internal` from the verified target bundle or `./manage.sh rollback --internal` from the verified previous bundle for compatible layouts. The corrected manager checks the archive, target API generation, database schema and instance before loading the local image. It checks the loaded image identity and platform before stopping the service, saves a verified offline backup and checks the tag again before startup. A failure after stopping requires operator review. No schema migration or automatic data restoration is performed. If health checks fail, keep writes closed, stop, preserve the failed tree and restore the matching snapshot if required. Reconcile any changes made since the snapshot. Do not downgrade incompatible data.
- `./manage.sh stop --internal` stops the server. `./manage.sh uninstall --internal` removes this Compose deployment while retaining persistent data, configuration, backups and local images. Remove only the reviewed OfficeBridge site under operator control and recheck other services. Never use a host-wide prune.

## Build and notices

From the corresponding full source workspace run `python -B packaging/server/build.py` with CPython 3.12. The script verifies pinned Linux wheels from PyPI, the base manifest, layer digests and uncompressed hashes and assembles an OCI layout with a Docker archive manifest under `dist/release/`. The digest-pinned official Python image uses Debian Bookworm inside the Ubuntu host. No Linux code is executed during cross-assembly. The first run needs HTTPS access to Docker Hub and PyPI. The optional `--docker` path uses the included Dockerfile and the same prepared application tree for a separate Docker build in an authorized isolated Linux environment. It uses the separate tag `officebridge-server:0.1.0-rc3-dockerfile` and does not create the release archive. Use a clean daemon without a running OfficeBridge installation for that comparison.

OfficeBridge is licensed under Apache License 2.0. See LICENSE. The base image retains its own Python and OS notices under `/usr/local/lib/python3.12` and `/usr/share/doc`. Linux wheel metadata and bundled notices are retained under `/app/vendor`. Use the exact packages in requirements-linux.txt and [Docker Official Images](https://hub.docker.com/_/python) for dependency provenance. Review all redistribution and source obligations before public release.
