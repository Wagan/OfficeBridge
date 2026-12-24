# OfficeBridge Server 0.2.1 RC1 · Ubuntu 24.04 LTS amd64

Source candidate. Use these instructions only after publication and authorization. For an upgrade, select `r` and confirm only `server-v0.2.1-rc1` with `y`. Keep Windows Agent 0.2.0 RC1.

**Existing 0.1.2, 0.1.3 or 0.2.0 installation.** Go directly to [Manual signed upgrades](#manual-signed-upgrades-from-012). Use the current signed manager. Preserve the existing configuration and data. Skip fresh installation, initialization and manual link creation.

Author: Vagan Sarukhanov
Company: Magnetoring LLC (Armenia)
Email: vagan@magnetoring.am

## Prepare the signed manager

Use a trusted root shell on Ubuntu 24.04 amd64 with Docker Engine, Compose v2, the local rootful Docker socket, Python 3.12, curl, OpenSSL, coreutils, tar and host Nginx. Review existing services, ports, mounts, backup storage and capacity before making changes. Never expose the Docker socket to the web container. Stop on any failed command or unexpected path. Use real root-owned directories protected from other writers.

Download the four files below from the same GitHub release `server-v0.2.1-rc1` into a new private directory. Start there. Confirm the SHA-256 fingerprint of the DER certificate through an independent trusted channel before using it. Never install it as a trusted root. Verify the detached signature over the original manifest and the exact archive **before executing any package code**.

```sh
set -eu
umask 077
archive=OfficeBridge-Server-0.2.1-rc1-linux-amd64.tar.gz
echo '9b96a3d9108a298009c777cf41711e77bda215d68f12ec4b00d17af547b0a3e1  OfficeBridge.cer' | sha256sum --strict -c -
openssl x509 -inform DER -in OfficeBridge.cer -pubkey -noout -out public.pem
openssl dgst -sha256 -verify public.pem -signature manifest.sig manifest.json
python3 -I -B - "$archive" <<'PY'
import hashlib, json, pathlib, sys
p = pathlib.Path(sys.argv[1])
m = json.loads(pathlib.Path("manifest.json").read_bytes())
with p.open("rb") as f:
    if (m["component"], m["tag"], m["platform"], m["file"], m["bytes"], m["sha256"]) != (
        "server", "server-v0.2.1-rc1", "linux-amd64", p.name, p.stat().st_size,
        hashlib.file_digest(f, "sha256").hexdigest()
    ):
        sys.exit("Unexpected server package")
PY
tar -tvzf "$archive"
```

Check that all entries are regular files immediately under `OfficeBridge-Server-0.2.1-rc1-linux-amd64/`. Reject links, duplicates and unexpected paths. Keep the archive and signing files alongside the extracted application for offline checks. Use a new release directory directly under `/opt/officebridge`. Never overwrite an existing release.

```sh
release=/opt/officebridge/server-v0.2.1-rc1
mkdir -p /opt/officebridge
mkdir "$release" "$release/signed" "$release/app"
install -m 0600 OfficeBridge.cer manifest.json manifest.sig "$archive" "$release/signed/"
tar --no-same-owner -xzf "$release/signed/$archive" --strip-components=1 -C "$release/app"
cd "$release/app"
sha256sum --strict -c SHA256SUMS
```

Every manager command rechecks the local signed manifest, archive, extracted files, checksums and image ID before using Docker. Keep both `signed/` and `app/` intact. If verification fails, stop and restore the exact authenticated package in a clean directory. Keep configuration and operational files outside the release.

## Fresh installation

1. Confirm that the Compose project `officebridge`, image tag `officebridge-server:0.2.1-rc1`, UID/GID 10001, data and configuration paths and `/opt/officebridge/current` are available. The read-only container runs as 10001:10001 with host networking. Verify the loopback port and existing sites. Allow at least 2 vCPUs, 2 GB RAM and 10 GB of free system space plus data, images, migration space and backups. Continue in the verified `app/` directory.

2. Only on a fresh machine, create isolated data and configuration directories. Ensure the backup path is on the intended encrypted volume before creating the private subdirectory. Do not change ownership of existing data. The installation ID binds the service to its data mount. Generate it once, retain it on upgrades and never reuse it for another instance.

```sh
umask 077
install -d -m 0700 /etc/officebridge /var/backups/officebridge
install -d -m 0700 -o 10001 -g 10001 /var/lib/officebridge
sed "s/^OFFICEBRIDGE_INSTANCE=$/OFFICEBRIDGE_INSTANCE=$(openssl rand -hex 16)/" \
  env.example > /etc/officebridge/server.env
```

The optional settings `OFFICEBRIDGE_UPLOAD_TIMEOUT=600` and `OFFICEBRIDGE_UPLOAD_IDLE_TIMEOUT=60` control total request body time and inactivity respectively. Use positive whole seconds (up to nine decimal digits). An existing rc2 environment without these keys uses the defaults. Recreate the service to apply changes. Keep the original environment for rollback because older management scripts reject extra keys. Keep Nginx body and proxy I/O timeouts above the idle interval (100 seconds in the template). An application timeout returns HTTP 408 with `error.upload_timeout`. Retry from the beginning.

For fresh installations the example sets `OFFICEBRIDGE_TRASH_MB=1024`, `OFFICEBRIDGE_TRASH_DAYS=30` and `OFFICEBRIDGE_TRASH_AUTO=1`. Upgrades from schema 1 always disable automatic cleanup. Review and save the effective policy in the administrator recycle bin. Saved changes persist across restarts. Hourly cleanup removes expired groups first and then the oldest dated groups over the limit. Undated groups stay protected from automatic removal.

Review `server.env` before proceeding. The original 0.1.0 archive contains an older 10 GiB example. Set the external quota to 5120 MiB before preflight. For later changes, check actual usage, backup capacity and free space, edit the external configuration and recreate the service after approval. Verify the effective limits via authenticated state. Use simple unquoted values without spaces, absolute local paths and disjoint directories. The operational profile uses `OFFICEBRIDGE_QUOTA_MB=5120` (5 GiB), `OFFICEBRIDGE_FILE_MB=128` (128 MiB), `OFFICEBRIDGE_PORT=18443` and `OFFICEBRIDGE_LANG=en`. Match any changes in the proxy template. Set `OB_RESERVE_MB` to a positive safety margin for each filesystem. It defaults to 1024 MiB. Keep credentials out of configuration and arguments.

3. Preflight checks Compose configuration, internal file hashes and space. Install loads the local image and compares its ID. Initialize once at an interactive terminal. Supply an administrator name and a unique password of at least 12 characters. Password entry is hidden. The POSIX server sets umask 0077 before touching storage. Verify owner-only permissions on the lock, database, TLS key and installation marker after initialization. Existing files retain their original modes. Initialization exits without starting a listener. An incomplete first setup requires offline review. Preserve the incomplete tree, then use a new empty directory for a fresh attempt.

```sh
./manage.sh preflight
./manage.sh install
./manage.sh init
sha256sum /var/lib/officebridge/localhost.crt
```

4. Compare the certificate file digest with the initialization output. Copy only the verified public certificate for Nginx. The backend key stays in the protected data directory. Start without prompts. Check the service, loopback listener and HTTPS. Stop and investigate if any check fails.

```sh
install -m 0644 /var/lib/officebridge/localhost.crt /etc/officebridge/backend.crt
./manage.sh start
./manage.sh status
ss -ltn
curl -q --noproxy '*' --fail --cacert /etc/officebridge/backend.crt https://127.0.0.1:18443/locales
```

5. Adapt `nginx.conf.example` as a separate site in the existing HTTP context. Replace both sample host references and configure the public certificate chain and protected private key. Use a dedicated hostname, never a path prefix. Preserve the original Host and verified backend TLS with SNI `localhost`. Check the generated backend certificate expiry before its one-year lifetime ends. Renew both trust endpoints under a reviewed maintenance procedure. Never turn verification off.
6. Have the host operator inspect the site diff, run `nginx -t` and approve a graceful reload only if all existing services remain safe. Verify through the public hostname with a trusted certificate. Check both roles, login, transfer and SHA-256 at 128 MiB and refusal at one byte over. Verify negative trust cases and service/VPN baselines. With a valid session or agent bearer token, `GET /api/compatibility` returns server version 0.2.1, minimum and maximum API generation 1 and schema version 2. Anonymous access is denied. No agent upgrade or mandatory client handshake is required for this server.

After successful fresh installation and HTTPS checks, create the initial link once from the verified application directory. The updater manages subsequent switches.

```sh
ln -sT "$release/app" /opt/officebridge/current
```

## WebDAV

The optional endpoint shares the existing HTTPS origin, user accounts, objects, database, quota and recycle bin. The default is off. Keep a single Uvicorn process for in-memory locks. No additional listener or storage mount is needed.

1. After approval, set `OFFICEBRIDGE_WEBDAV=1` in the protected `/etc/officebridge/server.env` of an installed 0.2.1 server. Use the signed manager to run `preflight`, then `stop` and `start` during maintenance. Verify `status`, the existing API and the agent. To disable, close editors, disconnect drives and repeat with the setting removed. Restarting clears locks.
2. Keep the existing Nginx route, host checks, verified upstream TLS and streaming. Preserve Authorization, Destination, If, Depth, Overwrite, Lock-Token and Timeout headers. Keep DAV verbs available, including OPTIONS at the site root. Do not enable a separate Nginx DAV filesystem handler. Never log credentials, request bodies or lock tokens.
3. Check anonymous PROPFIND refusal and authenticated Depth 0 and 1 listings at `https://files.example.org/dav/` with the actual hostname. Use an ordinary active account and verified TLS. Never enter Basic credentials over HTTP. Check Windows and Office policy before mapping a drive.

The implementation accepts a known PUT length and one writer at a time. Listings stop above 4,096 direct children. Windows may impose a lower limit. Lock leases last at most one hour per renewal. Direct editing needs a valid lock or an exact If-Match for PUT replacement. Replacing a MOVE or COPY destination requires a lock. Keep a separate copy on conflict. Recursive collection COPY and arbitrary property storage are unavailable. Native Windows and Office acceptance is pending.

## Maintenance, capacity and recovery

For ordinary maintenance run `sudo /opt/officebridge/current/manage.sh status`, replacing `status` with `preflight`, `stop`, `start` or `backup` as needed. Run one operation at a time. Use the active application directory for the relative commands below. After a standalone backup use `start` and check HTTPS and `status` before reopening writes.


- Quota includes active and trashed files, held and unclassified object bytes. Upload space is reserved before crediting replaced bytes. Startup checks all live and trashed references. Review `quarantine/` under the lock after stopping. The ceiling is 128 held items and the quota in held bytes. Preserve unknown files and `pending/` receipts. Back up the entire installation and validate references before any authorized relocation. Never purge to pass a capacity check. Restart and recheck usage after approved maintenance.
- Capacity checks group requests by filesystem. The data budget includes remaining quota growth, one upload, journal and database headroom, and a working copy. A new complete offline backup includes quarantine and configuration. Existing snapshots already consume free space. Image scratch uses a conservative estimate of four times the image archive size on the reported Docker root. Check separate containerd storage, external TLS files, logs, retention and any larger migration requirements independently. Refuse changes if space or filesystem accounting is uncertain.
- Pause the agent, drain requests and block writes. Run `./manage.sh backup` from the installed bundle. This stops the service and leaves it stopped. The utility takes the data lock and verifies the cold copy against source hashes, SQLite integrity and referenced objects including trash. Keep `snapshot-*` directories on encrypted storage. The script does not encrypt files itself. Protect the verified snapshot and retain the reviewed Nginx site, external keys, certificate chain, prior bundle and agent state. Never use `.incomplete-*` as a verified snapshot. Check the manifest again before recovery.
- Restore only into new directories with writes blocked. Verify all paths, hashes and the instance ID before switching. Restore the complete data tree with owner 10001:10001, root-owned private configuration and matching public backend trust copy. Restore external site material independently. Check the original ID, correct settings, permissions and image ID. Start and verify the database, access, histories, hashes, recycle bin and a two-way exchange before reopening writes. Never replace just SQLite.
- Use `upgrade` for normal updates and `recover` after an interrupted switch. The lower-level `update` and `rollback` commands operate from a separately verified compatible target directory. They stop the service and take a backup, but do not manage the transition journal or change `current`. Reserve them for an explicitly reviewed manual transition with a matching image, configuration and schema. Verify the active release link before resuming maintenance.
- `./manage.sh stop` stops the server. `./manage.sh uninstall` removes this Compose deployment while retaining persistent data, configuration, backups and local images. Remove only the reviewed OfficeBridge site under operator control and recheck other services. Never use a host-wide prune.

## Build and notices

From the corresponding full source workspace run `python -B packaging/server/build.py` with CPython 3.12. The script verifies pinned Linux wheels from PyPI, the base manifest, layer digests and uncompressed hashes and assembles an OCI layout with a Docker archive manifest under `dist/release/`. The digest-pinned official Python image uses Debian Bookworm inside the Ubuntu host. No Linux code is executed during cross-assembly. The first run needs HTTPS access to Docker Hub and PyPI. The optional `--docker` path uses the included Dockerfile and the same prepared application tree for a separate Docker build in an authorized isolated Linux environment. It uses the separate tag `officebridge-server:0.2.1-rc1-dockerfile` and does not create the release archive. Use a clean daemon without a running OfficeBridge installation for that comparison.

OfficeBridge is licensed under Apache License 2.0. See LICENSE. The base image retains its own Python and OS notices under `/usr/local/lib/python3.12` and `/usr/share/doc`. Linux wheel metadata and bundled notices are retained under `/app/vendor`. Use the exact packages in requirements-linux.txt and [Docker Official Images](https://hub.docker.com/_/python) for dependency provenance. Review all redistribution and source obligations before public release.


## Manual signed upgrades from 0.1.2

For the pilot handover, agree on a maintenance window and rollback procedure. Verify capacity, service coexistence and the retained previous image and bundle. Pause synchronization, drain requests and block external writes independently of the container. Leave the existing service running for identification. The upgrade manager stops it and creates one verified offline backup of OfficeBridge data and configuration. Abort on verification failure. Keep writes blocked until image identity, database integrity, HTTPS, authenticated API compatibility, files, users, tokens and settings have been checked. On failure follow the recovery instructions below. Do not simulate failures on live data.

An administrator can check under **Settings** without giving the web process control of Docker. In a host terminal run `sudo /opt/officebridge/current/manage.sh upgrade`. Press Enter for stable versions or enter `r` to also consider RCs. Check the exact tag and size. Confirm with `y` only during an approved outage. If the selection differs from the web page, cancel and check again. No scheduled operation is created.

For the 0.2.0 RC1 to 0.2.1 RC1 transition, keep WebDAV at its previously approved setting. Stop Agent work, drain active jobs and keep external writes and Agent access blocked until validation. Startup adds IPPS settings, verifiers and identifier mappings under Schema 2. Print Schema 1 and protocol 1 are unchanged. Verify that native printing starts disabled. Confirm the Agent reconnects without an update. Keep the existing Agent profile and journal.

### Native Windows printing over IPPS

This opt-in feature is for controlled acceptance. Windows profile isolation is still unverified. Keep it off on shared Windows computers. Web PDF printing remains available independently.

1. Keep the existing HTTPS virtual host on port 443. Serve only the expected public DNS name with a matching trusted certificate and full chain. Reject other Host values. Preserve the Host and Authorization headers and raw request path, disable request buffering, caching and access logging, and keep backend TLS verification on as in nginx.conf.example. Do not inject browser headers. The proxy must accommodate the configured PDF size plus up to 64 KiB of IPP framing. The sample 128 MiB body limit therefore admits slightly less than 128 MiB of PDF. Adjust only the approved site if needed. No new listener or CUPS service is required.
2. On the intended Windows computer, have IT verify the effective [ConfigureIppTlsCertificatePolicy](https://learn.microsoft.com/en-us/windows/client-management/mdm/policy-csp-printers#configureipptlscertificatepolicy) with **all** checks enabled for issuer trust, certificate usage, name and dates. Check the Microsoft IPP Class Driver is available. The Server cannot verify client policy. If strict checks are unavailable, use Web PDF. Never bypass a certificate error.
3. Sign in as administrator at the canonical public URL. Use **Settings → Windows printing (IPPS) → Enable IPPS**. This pins the host used for IPP addresses. Publish only approved printers through Agent 0.2.0 RC1. Each user opens **Printers → Windows printing (IPPS)**, generates a personal print password and saves the displayed print login and password securely. The password appears once for up to 60 seconds. Never use an Agent token or Web password in a printer prompt.
4. Copy the printer address from that panel. For the Windows [Add-Printer command](https://learn.microsoft.com/en-us/powershell/module/printmanagement/add-printer), replace only the leading `ipps://` with `https://`. Use a unique local name per queue. Example with a synthetic ID, after IT approval and with elevation if required:

   ```powershell
   Add-Printer -Name "OfficeBridge Alpha" -IppURL "https://exchange.example.invalid:443/ipp/printers/0123456789abcdef0123456789abcdef"
   ```

5. Confirm the driver and destination. Use the standard application print dialog as an ordinary user and provide personal print credentials when prompted. Inspect **Print jobs** in Web for held duplicates and uncertain outcomes. Release a possible duplicate only after confirming that another copy is intentional. Windows spool submission cannot confirm paper delivery. Check the device before resubmitting uncertain work.
6. Replacing or revoking a print credential invalidates it on every device. Remove the corresponding saved IPP entry in Windows Credential Manager before entering the replacement. Disabling IPPS clears all print credentials and unfinished document reservations. Already accepted jobs remain in the common queue. Cancel them separately if needed. On a host change, disable and re-enable on the new approved host, then provision fresh credentials and queue addresses.

### Web PDF operations

Printers remain unpublished until the office operator selects them in the updated Agent. IPPS is disabled by default. Use Settings to adjust the independent print limits. Keep the reverse proxy body cap compatible with PDF uploads. Reserve disk space for the print quota in addition to shared files, staging and offline backups. Protect the private print directory exactly like the database. Never serve it through Nginx or WebDAV.

Use the signed offline backup action. It checks active payload hashes and adds a manifest-covered `print-restore` marker to the copy if work is outstanding or IPPS is enabled. Preserve the marker on recovery. For any external snapshot with uncertain print history, create an empty `print-restore` file in the restored data root before starting the restored 0.2 service, with the service stopped and client access blocked. Startup consumes the marker, withdraws publications, invalidates outstanding permits and records possible output as unknown. Compare the Agent journal and actual output before explicitly submitting new work. Preserve newer data and the current journal. Never overlay a stale copy on newer writes. Restoring a marked copy also disables IPPS and clears print credentials. Server 0.2.0 cannot interpret IPPS holds. Resolve or cancel held jobs, drain the queue, disable IPPS and withdraw publication before a planned downgrade.

The updater keeps verified rollback material, a private transition record and an atomic current link under `/opt/officebridge`. Allow up to 3 GiB for initial staging, plus the configured reserve, backups and Docker capacity. After interruption run `sudo /opt/officebridge/current/manage.sh recover` or use the same initial directory during handover. Review the recorded tags, phase and snapshot. An offline same-schema recovery can restart the previous build. If the new service already opened, recovery may finish the pointer switch only after checking the running target. It never replaces a live database. For incompatible schemas, preserve the failed tree, close writes, reconcile later changes and restore the matching complete offline data and configuration as described above before restarting. Keep verified backups and the previous bundle.
