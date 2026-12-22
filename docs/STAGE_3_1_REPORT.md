# OfficeBridge v0.1 — Stage 3.1 · Agent and server packaging

21.12.2026 · [Technical plan](STAGE_3_1_PLAN.md) · Source baseline `838b0cfe2927b0e02b6f4f2bdeb8386a74aeda90` with the Step 2 and Step 4 changes recorded below.

**[Pilot operation](#pilot-operation) has started. Stable release acceptance remains open.** The architect accepted the restricted Ubuntu deployment, server update and rollback, Nginx and [external HTTPS results](VPS_HTTPS_REPORT.md) within the tested scope. Agent 0.1.0 passed initial installation on a second Windows PC. The original and rc2 server candidates were built and all 211 automated tests passed. These are historical results from the accepted trial.

The [rc3 candidate](#server-rc3) replaced rc2 on the VPS. See the [deployment check](#rc3-deployment) for the Internet transfer result. Complete native rollback target selection, remaining installed-agent transfer and recovery checks, Windows lifecycle and sign-in checks, signing and authenticity verification, then finish the [Stage 3.1 and Stage 4 acceptance criteria](DEVELOPMENT_PLAN.md). No timeout or access policy change was part of this checkpoint.

**Build records.** See [server rc3](#server-rc3), [server rc2](#server-rc2), the [original candidate](#step-4--server-candidate) and the [Linux trial plan](STAGE_3_1_PLAN.md#rc2-linux-trial).

- Author: Vagan Sarukhanov
- Company: Magnetoring LLC (Armenia)
- Email: vagan@magnetoring.am

## Internal candidate accepted for build and initial installation

| Property | Final artifact |
|---|---|
| Installer | `dist\release\OfficeBridge-Agent-0.1.0-win-x64-Setup.exe` |
| Size | **12,322,768 bytes** |
| SHA-256 | `c2f81c44e01a1e12ef71a7aaa33de247ae562d6e1bd9835e5a55c39c4a376f54` |
| Digest file | Same path with `.sha256` appended |
| Unpacked executable | `dist\OfficeBridgeAgent\OfficeBridgeAgent.exe` |
| Unpacked directory | 974 files, 28,749,378 logical bytes |
| Trust | **Unsigned at initial build.** Windows reports `NotSigned`. No release key, test key, signed manifest, Git tag or GitHub Release was created during the build. |

The hash identifies this build and detects accidental changes. It does not authenticate its origin. Use an independently communicated expected digest for internal acceptance. An independently trusted key and verified RSA-3072 manifest remain mandatory for release. No commercial Authenticode certificate was acquired.

**Step 2 build workstation.** Only the Inno Setup compiler suite was installed there. The automated checks inspected the OfficeBridge installer as data and ran the unpacked executable in isolated profiles. Server packaging and API discovery were deferred to Step 4.

## Initial manual installation on Windows 11

The author and architect accepted the Windows agent build and initial installation on a separate physical PC running Windows 11. The installer’s SHA-256 after transfer matched the full digest recorded above. Installation completed successfully and created a desktop shortcut. The installed application launched successfully and displayed version 0.1.0 correctly. The author checked English, Russian and Armenian. Startup at sign-in was off by default.

**At initial installation.** Synchronization with the installed agent, updating, uninstalling and actual automatic launch at Windows sign-in have not been tested. Reinstallation, rollback and the remaining lifecycle checks are also pending. The default setting alone does not demonstrate startup behavior. The author prioritized server distribution preparation next, followed by the remaining installed-agent trials. All [mandatory criteria](STAGE_3_1_PLAN.md#6-implementation-order-and-acceptance) remain in force. Stage 3.1 is still open.

## Inputs and changes

- [Build script](../packaging/windows/build.ps1), [PyInstaller spec](../packaging/windows/agent.spec), [Inno Setup script](../packaging/windows/agent.iss) and [wheel lock](../packaging/windows/requirements-build.txt). Generated files remain under ignored `build/` and `dist/`. The final artifact is in `dist/release/` only. An earlier intermediate build in `build/initial-candidate/` is superseded. The final build includes the full author email in the installer description and the separate zlib notice.
- [Component metadata](../packaging/release/components.json) sets independent agent and server versions to 0.1.0 and each API range to generation 1. The installer and program use product name OfficeBridge Agent, company, author and email, text version 0.1.0 and numeric version 0.1.0.0. The stable installer AppId is `Magnetoring.OfficeBridge.Agent`.
- `agent/desktop.py` limits the source path adjustment to source execution and displays the version in the localized title. `agent/windows.py` uses the packaged executable with `--auto` when frozen and retains the source command. `agent/office_sync.py` protects the entire executable directory against overlap with the share. Synchronization, authentication, DPAPI, data formats and recovery algorithms are unchanged.
- The one-directory payload includes CPython, Tcl/Tk, TLS libraries, HTTPX, public CA roots, all three UTF-8 catalogs, the unmodified Apache 2.0 LICENSE, THIRD-PARTY-NOTICES.txt and component licenses. The certifi notice points to the corresponding source distribution. Tcl, OpenSSL and zlib license files are fetched from versioned upstream URLs and hash checked by the spec.
- Setup targets the current user without elevation. It specifies a Start menu shortcut, optional unchecked desktop shortcut and no new startup registration. It checks for a busy profile, rejects an alternate target and removes only an exactly matching startup command on uninstall. Installer-managed files are confined to the program tree and shortcuts. No recursive profile or share deletion is scripted.

## Build record and reproduction

Windows 11 x64, Windows PowerShell 5.1, CPython 3.12.10 x64, pip 25.0.1, Tcl/Tk 8.6.15 and Python OpenSSL 3.0.16. The project `.venv` was used only for checks. PyInstaller 6.22.3 and hooks 2026.11 were installed in dedicated build environments. The 14 exact Windows wheel versions and SHA-256 digests in the lock were checked against PyPI metadata before installation. No server or test stack is required in the builder.

| Input | SHA-256 |
|---|---|
| [Inno Setup 7.1.1 x64 vendor installer](https://github.com/jrsoftware/issrc/releases/download/is-7_1_1/innosetup-7.1.1-x64.exe) | `8a5a6711c3766a6e5fb74f280ba0e3551e719ce94538d901fdbd1f8f9920b3f0` |
| ISCC.exe 7.1.1 | `e0f9f1dc32032650c6629f6dee41eb6d20ba140e4e3c07c25d8a24f9ba781644` |
| python.exe | `4d6f5f81a4bca11191c4c7c6b43632694d0a4ce74e068619d8fdc161d469859a` |
| python312.dll | `9a0e3435aaa680d868150f87ab3e388ad2eebc22f87e036155c7b4eda8cd2120` |
| Bundled pip wheel | `c46efd13b6aa8279f33f2864459c8ce587ea6a1a59ee20de055868d8f7688f7f` |

Before installing the compiler, the downloaded file matched the [vendor release](https://github.com/jrsoftware/issrc/releases/tag/is-7_1_1) digest. Windows Authenticode validation returned Valid for Pyrsys B.V. The compiler was installed for the current user without reboot. ISCC reported 7.1.1.

1. Use a clean Windows x64 build workspace containing these changes. Provide the above Python with Tcl/Tk and the verified compiler. Keep existing application data outside the workspace. Archive any previous `dist/OfficeBridgeAgent` and same-name release files outside the output tree. The script refuses to replace an existing payload or installer.
2. Run from the repository root in PowerShell. Network access is required for pinned wheels and license texts. Supply `-Python` and `-Compiler` with verified executable paths if the defaults differ.

```powershell
powershell.exe -NoProfile -File .\packaging\windows\build.ps1
Get-FileHash .\dist\release\OfficeBridge-Agent-0.1.0-win-x64-Setup.exe -Algorithm SHA256
```

3. The script creates a fresh virtual environment under `build/`, performs a hash-required install and dependency check, validates catalogs, freezes the agent, collects notices and compiles the installer. Compare the output with its new checksum and record it before transfer. The build procedure is repeatable. Byte-identical output across rebuilds has not been demonstrated.

## Automated evidence

| Check | Result |
|---|---|
| Unchanged Stage 3 regression suite | **147 passed** in 284.99 s, no skips |
| [Distribution checks](../tests/test_distribution.py) | **8 passed** in 5.85 s, no skips with artifact checks enabled |
| Languages and dependencies | 3 catalogs × 256 keys, identical packaged JSON, build environment `pip check` passed |
| Frozen GUI | English, Russian and Armenian launches from copied program trees in Unicode paths on separate disposable Windows desktops. PATH limited to System32. Each created the test lock, displayed the expected localized title and version, closed with exit code 0 and left the synthetic settings unchanged. |
| Static and binary checks | Source and frozen startup commands, directory separation, installer policy, x64 PE headers, company, author, email, versions, checksum, LICENSE, hashes of CA bundle and certifi notice, package file types and paths passed. |

The first run of the new checks exposed two test assumptions. The certifi notice is 989 bytes and Inno pads version strings with spaces. The final checks compare the notice byte hash with the verified wheel and trim only trailing padding before exact metadata comparison.

An additional inspection read the PyInstaller entry archive, 329 PYZ modules and 155 base-library ZIP members. No server, pytest or Playwright modules were found in PYZ. File and archive scans found no matching private keys, embedded bearer tokens, selected credential patterns, local profile or workspace paths. The only PEM in the payload is the verified public certifi CA bundle. This is a targeted inspection of build inputs and output, without extracting the installer by running it. Optional PyInstaller warnings included CLI dependencies, alternative transports and conditional imports. Live HTTPS exchange from the installed executable remains to be verified.

Reproduce the two test groups from a prepared test environment with the existing Windows dependencies. Use a fresh PowerShell session and fresh temporary directories. The two groups together cover 155 cases.

```powershell
$lab = (New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid()))).FullName
$env:TEMP = $env:TMP = $env:LOCALAPPDATA = $lab
$env:OFFICEBRIDGE_DATA = Join-Path $lab 'server'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONUTF8 = '1'
$cases = Get-ChildItem tests\test_*.py -Exclude test_distribution.py,test_server_package.py,test_server_proxy.py
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider --tb=short -r f $cases.FullName
$env:OFFICEBRIDGE_CHECK_PACKAGE = '1'
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider --tb=short tests\test_distribution.py
```

## Manual procedure for the remaining checks and repeat installations

The Windows 11 result above records the completed trial. The following VM procedure remains available for the later isolated checks. It does not imply that every step was performed on the physical PC.

1. Take a snapshot of a disposable Windows x64 VM. Use a standard test user with no OfficeBridge profile, Run entry or existing installation and no Python, Git or Codex. Use the user's normal local profile. Keep the workstation, old test stores and live tokens out of scope.
2. Copy the **final** installer to the VM. Verify its length and SHA-256 against the independently confirmed values above. Stop on mismatch, unexpected elevation, security-policy refusal or an unexpected publisher. Do not disable Windows protections.
3. Run Setup only in the approved VM. Choose a language and review the desktop shortcut option. Confirm the program is installed under `%LOCALAPPDATA%\Programs\OfficeBridge Agent`. Check the Start menu shortcut, optional desktop shortcut, displayed version and absence of automatic startup.
4. Launch from Start. Use a new isolated HTTPS server, verified public certificate, temporary token and separate empty exchange folder. Check all three languages and bidirectional transfer with SHA-256 comparisons. Confirm settings and state under `%LOCALAPPDATA%\OfficeBridge`. Preserve the share's hidden `.officebridge` directory. Never use a private TLS key as the agent certificate.
5. In the VM, check the busy-agent refusal. Close the agent and snapshot program files, profile, share and external certificate. Reinstall and check that authentication and confirmed state survive. Uninstall and verify owned binaries and shortcuts are removed while settings, token, state, certificate, files, trash and recovered items survive. Reinstall as the same user. A same-version reinstall alone cannot establish cross-version upgrade or rollback safety.
6. Record results separately. Real Windows sign-in startup, offline recovery and disablement remain mandatory in Step 3 before v0.1 release. Follow the [sign-in checklist](STAGE_3_MANUAL.md) with the installed executable. Retain the Stage 3 limitations, including Russian-layout shortcuts. Do not publish this candidate.

## Server rc2

**22 December 2026 · Unsigned internal candidate.** The new archive is `dist\release\OfficeBridge-Server-0.1.0-rc2-linux-amd64.tar.gz`. The adjacent checksum file appends `.sha256`. The original remains in the same directory. Neither package is approved for public release.

Both use Server 0.1.0, authenticated `GET /api/compatibility`, API generation 1 and SQLite schema 1. The endpoint does not distinguish builds. The rc2 image carries `am.magnetoring.officebridge.build=rc2`. The Compose image, OCI annotations, Docker archive tag and manager agree. The optional independent Dockerfile comparison has a separate `-rc2-dockerfile` tag. The rc2 example uses 5120 MiB of configurable quota and 128 MiB per file. Keep the existing external environment during upgrade.

| Identifier | Original candidate | rc2 |
|---|---|---|
| Archive | `OfficeBridge-Server-0.1.0-linux-amd64.tar.gz` | `OfficeBridge-Server-0.1.0-rc2-linux-amd64.tar.gz` |
| Bytes | 53,332,257 | 53,332,847 |
| Archive SHA-256 | `bcf7d8fdc9255bed9edf6c19793b11ae57dd2a2a4bc6d66f2065738500cfe982` | `1ec51b74b950b0c9c0cb9a6e33a847a208685cdc6536ef5e11440db0a693979a` |
| Image tag | `officebridge-server:0.1.0` | `officebridge-server:0.1.0-rc2` |
| image.tar SHA-256 | `1463d561b908f3e8d54ea3db7aab727b57e6b9b589b89ef98d7abaa441e4b7e6` | `27ec08792194d3c2277ff3886430b8391a004121111457b44546c91d2d32dc9d` |
| Manifest SHA-256 | `a742c1eb6f33ac58eb1e0e0584528ca27eed663c9ade022b96db8057b1d25609` | `64d41ea450a7dbd17bcae5a581ca40e2e79f33cd3e09050305929ca6837dec4a` |
| Configuration SHA-256 | `a491fb273ef5bc14dc31926e7f645b14dd41a466b6b83a29780cffdae105a6d1` | `a4bd8daf0c01f74278b1e0f4bcba6dae9ac44926fb5aa130113b79f9ced01010` |

Two CPython 3.12.10 processes repeated the rc2 cross-assembly with pinned inputs. The first used the normal release directory and the second a new temporary output directory. Only the two rc2 runs are compared for reproducibility. Their archives and checksum files matched byte for byte. The original candidate and rc2 have distinct contents and digests. The builder refuses to overwrite different bytes under an existing name. The original archive, Windows installer and both original checksum files retained their pre-build hashes. The unchanged installer SHA-256 is `c2f81c44e01a1e12ef71a7aaa33de247ae562d6e1bd9835e5a55c39c4a376f54`.

All 11 internal checksums per bundle, both image descriptor chains and all five layers per image passed verification. The extracted rc2 manager verified its own image offline. The archived launcher contains the POSIX 0077 mask. All three language catalogs passed with 256 keys each.

**Windows automation passed 211/211 with no skips.** With both artifact switches and the existing portable loopback proxy enabled, pytest passed 156 cases outside `test_server_package.py` in 293.27 s and all 55 package cases in 27.41 s. The three additions cover the second real archive and incorrect build labels during both update and rollback. The rc2 contract rejected the original tag. The original archive was also verified against its pinned historical contract. The tests use simulated engine responses and do not prove Linux runtime behavior.

**Linux follow-up.** The build step involved no VPS access. The separately authorized [VPS update trial](VPS_UPDATE_REPORT.md) subsequently verified the original → rc2 → original → rc2 sequence and initial file modes. The original target required an in-memory selection of its release metadata in the corrected manager. Public deployment and broader acceptance remain open.

## Step 4 — Server candidate

**Original unsigned artifact at build time.** The subsequent restricted Linux trial was accepted. See [rc2](#server-rc2) for the previous build and [rc3](#server-rc3) for the deployed candidate. No registered WSL distribution, local Docker engine, Docker or Podman CLI or usable isolated Linux VM was found. The Windows WSL launcher alone does not provide a test environment. No system component was installed. No live server, prior store, VPS or Windows installer was used for the server build. The Windows installer digest was checked separately.

| Item | Result |
|---|---|
| Distribution | `dist\release\OfficeBridge-Server-0.1.0-linux-amd64.tar.gz` |
| Size | 53,332,257 bytes |
| SHA-256 | `bcf7d8fdc9255bed9edf6c19793b11ae57dd2a2a4bc6d66f2065738500cfe982` |
| Checksum file | Same path with `.sha256` appended |
| Image tag | `officebridge-server:0.1.0`, linux/amd64 |
| Image configuration digest | `sha256:a491fb273ef5bc14dc31926e7f645b14dd41a466b6b83a29780cffdae105a6d1` |
| Base | Official Python 3.12.16 slim Bookworm, amd64 manifest `sha256:139b4d7d7a59d354cc889099e972f4b3e1652b71ee03209024e74c76660d8ac7` |

### Build and operation

See the [installation and operations guide](../packaging/server/README.md) inside the archive and in the repository. The [builder](../packaging/server/build.py) cross-assembled the OCI image and Docker archive manifest on Windows without a Docker daemon. It verified the selected base and [17 pinned Linux wheels](../packaging/server/requirements-linux.txt) and included their metadata and notices. Dependency markers were checked for Linux x86-64 on Python 3.12.16. Two consecutive runs with the same inputs produced identical archive hashes. This verifies reproducibility on the build host. It does not establish that Docker can load and start the image. The separate Dockerfile build path remains untested.

The tarball contains `image.tar`, `image.id`, `SHA256SUMS`, Dockerfile, Compose, configuration and Nginx templates, management scripts, dependency lock, LICENSE and instructions. The [Compose definition](../packaging/server/compose.yaml) specifies UID/GID 10001, dropped capabilities, no privilege escalation, read-only root, no implicit pulls and a persistent external data mount. Host networking passed the restricted Linux coexistence checks. The archived example specifies 10 GiB. On 22 December the owner selected a configurable 5 GiB operational quota (5120 MiB) and retained the 128 MiB file limit. The external environment overrides the original example without rebuilding. Source defaults remain 512 MiB and 32 MiB respectively.

The server entry point separates interactive `--init` from unattended `--serve`. The latter requires a matching installation identifier, initialized database, schema marker, active administrator, storage directories and TLS pair. Existing source startup without arguments remains available. The [compatibility route](../server/app.py) returns server version 0.1.0, API range 1–1 and schema version 1 for an authenticated browser session or valid bearer token. Existing agents can continue without calling it. No client-side gate was added.

The [operator utility](../packaging/server/manage.py) estimates additional capacity per filesystem for growth, temporary uploads, database work, staging, full backup including quarantine, image overlap and a configurable reserve. It verifies offline copies by SHA-256, SQLite integrity and all object references. Provide encrypted backup storage separately. The original Ubuntu trial exercised Docker control, verified backup and actual mount permissions. The corrected image replacement and rollback still require Linux testing. The scripts explicitly target internal trials. No permanent signing key, signed release or publication was created.

### Test evidence

| Run | Evidence |
|---|---|
| Existing regression and agent distribution suite | **155 passed in 281.88 s** with the Windows artifact checks enabled. The existing installer was neither rebuilt nor launched. |
| [16 server checks](../tests/test_server_package.py) and [one proxy check](../tests/test_server_proxy.py) | **17 passed in 36.52 s** on Windows. The two groups together cover 172 successful cases. |
| Initialization and persistence | Test-only terminal input was substituted for administrator creation. Verified refusal on noninteractive init, duplicate init, empty or wrong mount, incomplete TLS material, missing database, unexpected schema, disabled administrator and missing objects. A real unattended source process restarted with the same credentials, token, revision, share and trash. The existing agent engine exchanged files without a compatibility handshake. |
| Compatibility and capacity | Anonymous and revoked requests failed. Both roles and a valid agent token read the exact no-store response without revision or heartbeat changes. Profile limits and quarantine accounting matched. Simulated insufficient space on a common filesystem and on an independent backup volume blocked the operation. |
| Backup and archive | A fresh offline copy preserved configuration, storage and quarantine. Damage to a copied object was detected. Validated the outer checksum, internal checksums, OCI index, manifest, config, compressed and uncompressed layer digests, platform, startup command, numeric user, expected resources and Linux extension headers. No runtime database, private key or test certificate appeared in the application layer. The shell wrapper passed a Bash syntax check. |
| Native proxy transfer | Used [portable Nginx for Windows](https://nginx.org/en/download.html) 1.30.9 in a disposable local directory. Its detached signature verified with the [vendor-published key](https://nginx.org/en/pgp_keys.html) for Roman Arutyunyan. Both TLS hops used separate temporary certificates. The template was adapted for loopback hosts, ports and paths. Nginx configuration checks passed. Trusting the wrong upstream certificate produced HTTP 502. A 134,217,729-byte request returned 413 without another entry. |
| 128 MiB through Nginx | Final 134,217,728-byte upload and metadata check took 2.828 s. Download took 3.453 s. Source, stored metadata and saved file shared SHA-256 `5492a1b9bb1b3ed9c2ce05871632691b780acf2de408acabc09cd2ddc848c0c0`. These local timings exclude data generation and post-download hashing. |

Run from a fresh isolated PowerShell environment as described under Automated evidence, with the original Windows candidate present. Supply the verified portable executable path through `OB_TEST_NGINX`. The first command builds the archive without Docker. The last two commands reproduce the two test groups.

```powershell
python -I -B packaging/server/build.py
$env:OFFICEBRIDGE_CHECK_PACKAGE = '1'
$env:OB_CHECK_SERVER_PACKAGE = '1'
$env:OB_TEST_NGINX = (Resolve-Path .\build\server4\portable\nginx-1.30.9\nginx.exe).Path
$existing = Get-ChildItem tests\test_*.py -Exclude test_server_package.py,test_server_proxy.py
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider --tb=short $existing.FullName
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider --tb=short tests/test_server_package.py tests/test_server_proxy.py
```

### Local corrections after the Linux trial

**22 December 2026.** The accepted [Ubuntu trial](VPS_OFFICEBRIDGE_REPORT.md) used the original unsigned archive. Local import, non-root host networking restricted to loopback HTTPS, login, compatibility, synthetic file operations, restart and small offline backup and restore passed. The main instance reported 5 GiB and 128 MiB per file. Exact quota exhaustion used a 2 MiB isolated copy. The trial needed independent image verification and manual restriction of two files. No VPS access or new build occurred during this follow-up.

- **Image verification.** The Python implementation of `manage.sh` now validates the single Linux amd64 index, [OCI manifest](https://github.com/opencontainers/image-spec/blob/main/manifest.md), configuration pinned by `image.id`, stored layer hashes and ordered [uncompressed DiffIDs](https://github.com/opencontainers/image-spec/blob/main/config.md#layer-diffid). [Docker load](https://docs.docker.com/reference/cli/docker/image/load/) also restores tags, so the Docker archive mapping must agree before import. For [different Docker stores](https://docs.docker.com/engine/storage/containerd/), the inspected ID must equal the verified manifest or configuration digest. Platform, layer order and any returned descriptor must also match. Trust in the outer package remains a prerequisite.
- **Update and rollback.** Before stopping, validate Compose target, installation ID, schema 1, generation 1 support and local import and inspection. Recheck the tag after the locked backup. A changed tag blocks activation. No other release pair is certified.
- **Permissions.** The POSIX process sets umask 0077 before storage access, including initialization and subsequent service launches. The Windows branch leaves the mask alone. This change does not repair existing files.
- **Windows regression results.** 208 passed, zero skipped (172 previous and 36 new). With the three artifact and portable proxy settings above, pytest ran all files except `test_server_package.py` (156 in 307.33 s), then that file (52 in 26.19 s). Two initial mask tests used inconsistent mock environment lookups. After correcting the fixture the entire group passed. Tests exercised Windows source initialization, simulated POSIX call order, the retained archive, mock Docker responses, corrupted inputs, early refusal and a tag change during backup. For the exact original tarball only, the archived launcher is checked against its original SHA-256. Both distribution checksums still match.
- **Follow-up.** The Linux trial verified rc2 creation modes, the manifest-ID engine, backup, update and controlled rollback. The configuration-ID path was simulated. The independent Dockerfile build on an isolated host, a second image store, service removal, signed release checks and the remaining Windows trials are outstanding. See the [HTTPS report](VPS_HTTPS_REPORT.md) for the transfer limits.

### Linux acceptance at build time

**22 December follow-up.** The owner authorized a loopback trial on the existing VPS. The [VPS report](VPS_OFFICEBRIDGE_REPORT.md) records completed checks, the management script incompatibility and current outstanding items. The following list preserves the original build-time assessment.

Provide a separate disposable Ubuntu 24.04 LTS amd64 VM with a snapshot, 2 or more vCPUs, preferably 4 GiB RAM and 50 GiB free for synthetic trials. Use preapproved local Docker Engine, Compose v2 and host Nginx on a private test network. Do not join the production VPN. Rehearse a competing virtual host and synthetic WireGuard traffic. Compare listeners, routing, firewall rules and service availability before and after the trial.

Run the independent Dockerfile build in a clean environment and verify archive import, Compose rendering, non-root isolation, storage permissions, interactive initialization, restart, backup and full restore, service removal, verified proxy TLS and 128 MiB transfer on Linux. Keep upgrade and rollback trials, release signature verification, the installed-agent exchange and real Windows sign-in acceptance open. The Windows proxy trial does not substitute for Linux execution.

## Server rc3

22.12.2026 · Local unsigned candidate. The owner confirmed access from a second external IP after the earlier Nginx restriction was lifted. No VPS, proxy or firewall changes were made for rc3.

| Artifact | Value |
| --- | --- |
| Archive | `dist/release/OfficeBridge-Server-0.1.0-rc3-linux-amd64.tar.gz` (53,334,821 bytes) |
| SHA-256 | `002ecd21d8b1dc3d70faa87b6b8c95222eea2cf2e80fc5c7eab3fad43270e07c` |
| Image tag | `officebridge-server:0.1.0-rc3` |
| image.tar SHA-256 | `22ead946321608edb9a2031582e2cb33ca1c63d0c1915cc1e71be0e868122ae0` |
| Manifest SHA-256 | `b7c857e1d9ecd5458849422623c55bfd036a603f7269a0633bf32361020e7072` |
| Configuration SHA-256 | `abae5b07cf841c50742e8406db467949083b89ff631f956085f3a281e659ca89` |

Two final runs of `python -I -B packaging/server/build.py` with separate output directories produced byte-identical archives and SHA-256 sidecars. The original, rc2 and Windows installer hashes still match the accepted records. The operational profile remains 5 GiB, 128 MiB per file, API generation 1 and schema 1. Storage, synchronization and authorization algorithms are unchanged.

### Upload behavior

- In external `server.env`, `OFFICEBRIDGE_UPLOAD_TIMEOUT=600` limits the entire file body and `OFFICEBRIDGE_UPLOAD_IDLE_TIMEOUT=60` limits the wait for the first or next nonempty block. Omitted settings use these defaults. Both take positive decimal seconds of up to nine digits. Apply by recreating the service after approval. Keep the prior environment for rollback because older management tools reject unknown settings.
- The [monotonic asyncio deadline](https://docs.python.org/3.12/library/asyncio-task.html#asyncio.timeout_at) follows the earlier limit. Progress never extends the total budget. Expiry returns HTTP 408 with `error.upload_timeout` and the existing error envelope. Pending data and markers are cleaned up and the upload slot is released. Size and SHA-256 verification still precede publication. Small JSON requests retain their separate 90-second limit.
- The Nginx template streams both directions. Its 100-second [client body](https://nginx.org/en/docs/http/ngx_http_core_module.html#client_body_timeout) and [proxy I/O](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_send_timeout) intervals exceed the 60-second idle limit. Review these intervals if increasing inactivity tolerance.
- The web client uses fetch without an application deadline and resolves the new message in English, Russian and Armenian. Agent 0.1.0 streams with [HTTPX timeouts](https://www.python-httpx.org/advanced/timeouts/) of 30 seconds per I/O operation. A stalled write or response can time out earlier. Its frozen catalogs predate this message and display the generic HTTP 408 fallback. No agent rebuild is needed for progressing transfers. A dedicated message in the installed binary would require an approved rebuild.

### Local verification

The first regression run detected an encoding error in the rename audit separator. The affected Unicode strings were restored before the final two builds. The preliminary archive was excluded from release output.

- Final run on Windows with Python 3.12.10: **217 passed in 455.93 seconds**, no skips (211 existing scenarios plus four deadline cases, configuration validation and rc3 archive verification). Command: `python -B -m pytest -q -p no:cacheprovider --tb=short -ra tests --durations=6` with `OFFICEBRIDGE_CHECK_PACKAGE=1`, `OB_CHECK_SERVER_PACKAGE=1`, `OB_TEST_NGINX` pointing to portable Nginx 1.30.9 and `OB_SLOW_UPLOAD=1`. The archive checks cover both prior candidates, rc3, the image layers and packaged sources.
- Synthetic HTTPS transfers used shortened 3-second total and 1-second idle deadlines for first-byte silence, interrupted progress, continuous progress past the total deadline and a successful transfer longer than the idle interval. Failures preserved revision, usage and entries, left no pending uploads and allowed retry. The TCP reset regression also passed. The full 600-second wait was not timed.
- The paced 128 MiB loopback test exceeded 100 seconds through Nginx with certificate verification on both hops, a 30-second HTTPX operation timeout and matching SHA-256 after download. The first timed run recorded 105.063 seconds up and 3.406 seconds down. The final suite repeated the duration, hash and 128 MiB plus one byte rejection checks. A separate default-idle check through Nginx returned HTTP 408 and `error.upload_timeout` at 60.015 seconds, with unchanged revision and no partial file or marker.
- `python -I -B officebridge_i18n.py --check` passed for 258 keys in each of three languages. The two new messages cover upload expiry and invalid timeout settings. No manual linguistic review was performed.
- At local build time, Linux deployment was pending. The subsequent pilot covered initial synchronization. Client-specific boundary and retry checks remain open.

### rc3 deployment

22.12.2026 · The transferred archive matched the rc3 SHA-256 above. The manager verified internal checksums, storage capacity, Compose target, image identity and schema compatibility. The rc2 manager stopped the service and verified a locked data and configuration snapshot before the environment changed. The rc3 update manager created a second verified snapshot with the new settings, loaded the image locally and started the service. Both snapshots, the rc2 archive, release directory and image remain available. For a controlled return, preserve newer writes, restore the original environment without the new keys and select the rc2 release directory and its manager explicitly. No rollback was exercised this time.

Before the test upload, the entire live data manifest matched the first snapshot byte for byte, including SQLite, objects and TLS material. Integrity, foreign keys, object hashes and configuration checks passed. The running non-root container reported the 600-second total and 60-second inactivity settings. External HTTPS login worked before and after the switch. Anonymous state requests returned 401. The authenticated API retained Server 0.1.0, API generation 1, schema 1, 5 GiB quota and 128 MiB file limit.

Nginx configuration validation passed. The live proxy retains 100-second body and upstream I/O intervals, unbuffered streaming, a 128 MiB body limit and upstream TLS verification. The backend remains loopback-only. Nginx, Docker, SSH, WireGuard and Zabbix were active. No access restriction or network change was applied.

A Windows HTTPX client using verified public HTTPS uploaded exactly one synthetic 134,217,728-byte file in **112.515 seconds** (HTTP 200), exceeding the old 90-second limit. Download took **112.453 seconds**. Source, upload response, stored metadata and downloaded bytes matched SHA-256 `a09b54f8713be921f2b27d1b48e1da48fde4ac82f5c4f03329b122b1133b2c20`. Post-upload database and object checks passed. Existing objects remained unchanged. Logout returned 200. The test file remains in the share and counts toward quota. The unsigned rc3 candidate remains running. This was an API transfer, before the installed-agent pilot began.

### Pilot operation

The owner and architect accepted the rc3 deployment and the start of pilot operation. The installed Windows Agent 0.1.0 connected to the live server and completed the initial synchronization of a real office folder containing approximately 1.1 GiB. The first user began pilot use. The project is collecting user reports and feature requests. The separate 128 MiB Internet round trip above used the API client.

**Publication review.** SHA-256 was recalculated for the two existing artifacts and matched both the recorded digests and the corresponding checksum files. Neither package was rebuilt. No tests were repeated.

| Internal candidate | Verified SHA-256 |
| --- | --- |
| `OfficeBridge-Server-0.1.0-rc3-linux-amd64.tar.gz` | `002ecd21d8b1dc3d70faa87b6b8c95222eea2cf2e80fc5c7eab3fad43270e07c` |
| `OfficeBridge-Agent-0.1.0-win-x64-Setup.exe` | `c2f81c44e01a1e12ef71a7aaa33de247ae562d6e1bd9835e5a55c39c4a376f54` |

At pilot entry both packages were unsigned internal candidates. Stable publication requires the signed manifest, independent verification of the trusted key and completion of the outstanding Stage 3.1 and Stage 4 acceptance checks, including Windows lifecycle and actual startup at sign-in.

## Pre-release source references

[Server 0.1.0 RC3](https://github.com/Wagan/OfficeBridge/releases/tag/server-v0.1.0-rc3) · [Agent 0.1.0 RC1](https://github.com/Wagan/OfficeBridge/releases/tag/agent-v0.1.0-rc1)

Both GitHub releases are marked as pre-releases. Each has eight assets. GitHub asset digests matched the local package, SHA-256 file, manifest, detached signature, public certificate, certificate fingerprint file, public key and installation guide. All 16 files were also downloaded over HTTPS without authentication and matched the local SHA-256 digests. Both remote tags resolved to the commits below.

| Pre-release tag | Source reference | Evidence |
| --- | --- | --- |
| `server-v0.1.0-rc3` | [66d1c736e1668ee8c7b7bf2aeead6c567be2e9b6](https://github.com/Wagan/OfficeBridge/tree/66d1c736e1668ee8c7b7bf2aeead6c567be2e9b6) | All 16 first-party and license files in the application layer and the packaged deployment files matched the Git blobs. The archive and internal checksums matched. |
| `agent-v0.1.0-rc1` | [254272cfc07952295be0f07fe8ed06b3c150e4a4](https://github.com/Wagan/OfficeBridge/tree/254272cfc07952295be0f07fe8ed06b3c150e4a4) | The installer digest matched the accepted build. The retained frozen catalogs and component metadata matched this revision. RC1 is a release label for the unchanged Agent 0.1.0 installer. It has no Authenticode signature. |

These commits record the corresponding source after assembly. The agent mapping uses build records and retained resources. No independent binary reproduction was performed for this review. The later rc3 source adds two server-only translation keys absent from the installer. Both packages target API generation 1. Stable acceptance remains open.

### Manifest signing

The owner approved signing on the existing Windows workstation. The permanent RSA-3072 key is stored outside the repository as encrypted PKCS#8 with AES-256-CBC and 600,000 PBKDF2 iterations. The owner supplies the passphrase in a local masked dialog. The signing process used the encrypted file after reopening it. External backup is the owner's responsibility and has not been verified.

The **OfficeBridge.cer** SHA-256 fingerprint is `9b96a3d9108a298009c777cf41711e77bda215d68f12ec4b00d17af547b0a3e1`. Confirm this fingerprint through a separate trusted channel before first use. The DER certificate is a public key container. Never install it as a trusted root. The public PEM carries the same key.

Each distribution retains its original bytes. The RSA PKCS#1 v1.5 signature authenticates the exact UTF-8 manifest with SHA-256. Windows PowerShell/.NET and OpenSSL 3.5.8 on Windows verified both signatures. The .NET verifier also rejected altered manifests. Native Ubuntu verification remains outstanding. The agent installer has **no Authenticode signature**. No functional tests were repeated. Neither pre-release represents stable acceptance.
