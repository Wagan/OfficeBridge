# Stage 0.1.2 — Simplified Component Updates

**Accepted by the author within the agreed pilot scope.** Both components entered pilot use at 0.1.2 RC1. Server subsequently advanced to 0.1.3 RC1. See [results and remaining limits](#pilot-acceptance-and-remaining-limits), the [development plan](DEVELOPMENT_PLAN.md) and [Specification 1.2, section 7.1](SPECIFICATION.md). The pilot decision superseded the original Ubuntu lab sequence. Stable release acceptance remains open.

## What users do

| Component | Check | Apply |
|---|---|---|
| Installed Agent, Windows x64 | Select **Check for updates** in the agent window. | Select **Update**, complete the existing per-user Inno Setup wizard and reopen the agent. No administrator rights or developer tools required. |
| Server, Ubuntu 24.04 amd64 | Select **Check for updates** in the admin panel or run the host command directly. | Copy one fixed command, `sudo /opt/officebridge/current/manage.sh upgrade`, into the server terminal and confirm the displayed version and downtime once. |

Show installed and offered versions including RC number, channel, download size, compatibility, release link and next action in English, Russian and Armenian. Distinguish up to date, incompatible, unavailable and verification failed. A check never installs anything. No scheduled checks, silent downloads of installers, forced updates, new service or update server. Each component updates independently.

The admin page only displays release information and the fixed command. The host independently resolves and verifies the candidate. Give the web process no Docker socket, sudo, host shell, writable management path or privileged job queue. The terminal remains usable without the web panel.

## Discovery and trust

1. Reuse a small Python module for both clients and host tooling. On request, list public releases from `https://api.github.com/repos/Wagan/OfficeBridge/releases` over verified HTTPS. Follow bounded pagination, filter out drafts and select only the requested component. Treat an incomplete result, timeout or rate limit as an inconclusive check. Never send OfficeBridge credentials, local paths or instance data to GitHub.
2. Match exact `agent-vX.Y.Z` or `server-vX.Y.Z` tags with optional `-rcN`. Compare numeric parts, with RC2 before RC10 and final after all RCs of that version. Default to stable, with an explicit **Include release candidates** option for pilot users. Require consistent pre-release flags. Use the installed build identity, since the base version alone cannot distinguish RCs. Skip equal and older releases. Never infer one component's latest version from the repository-wide latest release.
3. Keep the existing release assets, signing process and developer workflow unchanged. Pin the independently verified SHA-256 of the existing DER certificate in trusted installed code. Verify `OfficeBridge.cer` against it and verify `manifest.sig` over the original `manifest.json` bytes using RSA-3072 PKCS#1 v1.5 with SHA-256. Use host OpenSSL and Windows native verification (prototype with .NET via a fixed local PowerShell invocation). No private key, certificate installation, execution-policy bypass or new runtime service. A changed pin requires a separate trusted decision.
4. Before offering an update, validate signed component, tag, version, platform, certificate fingerprint, algorithm, API range, schema metadata and exact asset name. Reject duplicates, malformed fields or conflicting metadata. Treat release notes as untrusted text. On explicit update, stream the selected asset into a private staging directory with bounded size, redirects restricted to GitHub delivery hosts and no arbitrary paths. Verify exact signed byte count and SHA-256, cross-check the checksum file and recheck before use. Never run downloaded instructions. Fail closed on any mismatch.

## Compatibility before interruption

- **Agent** — query the configured server's authenticated `GET /api/compatibility` over verified TLS using the existing agent credential. Require an API intersection with the candidate and a known supported server schema. The agent manifest's historical `server_schema` is not a local profile format or a strict equality gate. Agent 0.1.0 works with API 1 on schemas 1 and 2. Require a supported local profile format separately. If offline or unauthorized, defer installation without changing synchronization.
- **Server** — compare the running and candidate API ranges, signed target schema, actual SQLite `PRAGMA user_version` and the target manager's tested migration paths. Preserve generation 1 for the installed agent fleet. Initially allow only known compatible pairs, including schema 2 to 2 and the tested 1 to 2 migration for an explicitly supported target. Reject unknown transitions, schema downgrades and loss of API 1 before stopping. Never require a simultaneous agent upgrade.

## Installation and recovery

**Windows.** Download and verify while the agent remains usable. Keep a verified previous installer available before replacement. Finish the active operation, pause synchronization, save state and make a protected consistent profile snapshot. Keep the share and its hidden metadata outside installer ownership. Launch the verified wizard and exit cleanly so the existing profile lock is released before replacement. Abort on a busy profile. Preserve the AppId, installation path, DPAPI token, settings, language, startup choice, local bin and recovery files. On reopening, check version, profile, folder ownership and server compatibility before resuming the prior sync mode. On cancellation or failure, offer reopening, repair or reinstalling the previous verified build. Restore a matching profile only when necessary and safe. Never reset state or overwrite newer user files.

**Ubuntu.** Extend `packaging/server/manage.sh` and `manage.py`. Use a root-owned version directory per tag and an atomic `current` link. Serialize updates and record the actual previous directory, image identity, instance, configuration and backup reference outside the web container. Retain the previous verified bundle and image. Every administrative command uses the existing signed release verifier before Docker access. The unsigned lab option has been removed. Retain the signed evidence in `signed/` beside `app/` for offline verification.

1. Before downtime, verify free space for staging, images and full backup. Extract safely into a new private directory. Check internal `SHA256SUMS`, signed image tag and ID, OCI chain, Compose target, instance, mounts and loaded image using existing checks. Never pull a substitute image. Show the exact transition and request confirmation.
2. Reuse the target manager's stop, exclusive lock, verified offline data and configuration backup, optional transactional migration, image recheck and Compose start. Preserve `/etc/officebridge/server.env`, storage, accounts, tokens, certificates, bin policies, quarantine and recovery data. Keep client writes closed through migration and local health checks using an isolated loopback validation run before normal startup. Check database integrity, schema, API metadata, HTTPS and image identity. Promote the selected directory only after success.
3. On failure before reopening, keep writes closed, preserve failed data and use the recorded previous bundle and verified matching snapshot if required. Never run an older image against an incompatible schema. A host-side `recover` command should read the protected transition record after interruption and explain the safe next action. After writes resume, never restore an old snapshot automatically. Require reconciliation and explicit administrator approval before any potentially lossy recovery.

## First transition and acceptance

Existing Agent 0.1.0 and Server 0.1.1 RC1 lack these controls. Provide a one-time illustrated handover in the existing installation instructions. Use the current independent fingerprint and signed-package verification procedure, close the agent and run Setup, or run the verified target manager from the new host directory after identifying the previous installation. Record exact installed tags from verified releases. Subsequent updates use the controls above. Preserve manual verified installation as a fallback.

| Order | Acceptance evidence on isolated systems |
|---|---|
| 1. Shared check and verifier | Use prior signed manifests and simulated release lists. Cover mixed components, stable/RC ordering, pagination, offline and rate limits, tampered signatures, substituted keys, wrong targets, truncated downloads and unsupported API/schema. Every rejection leaves the running version and data untouched. |
| 2. Windows workflow | A standard user completes first transition and subsequent update without development tools. Test cancellation, locked profile, interrupted setup and previous installer recovery. Confirm DPAPI authentication, startup choice, sync state and unchanged file hashes. |
| 3. Ubuntu workflow | An administrator uses one command and one confirmation. Exercise same-schema update, supported migration, full disk simulation, failed backup, interrupted switch, failed health check and recovery. Confirm previous build selection, data hashes, accounts, certificates and policies. Verify the web container has no host management privileges. |
| 4. Independent acceptance | Run existing regressions plus new tests. Check old agent with new server and new agent with supported older server, all three languages and both user journeys without developer help. Confirm no automatic installation or forced restart. Record downtime and recovery outcome. |

No changes to synchronization, authentication, signing, release publication or storage algorithms are planned. Production trials require separate approval.

## Implementation record · 23 December 2026

**Scope.** Both source components identify as 0.1.2 RC1 with API generation 1. Server schema remains 2. At this point the versions identified development sources. Both tags were published later. No installer or server distribution was built during the source implementation run. The later private lab builds are recorded below. The existing synchronization, storage, authentication and release publishing procedures are unchanged.

- `officebridge_updates.py` handles component-specific GitHub release pages, stable and opt-in RC ordering, HTTPS delivery, bounded downloads, certificate pinning, original manifest bytes, signed names, sizes, digests and checksum sidecars. It uses the existing public certificate fingerprint recorded in the [signing report](STAGE_3_1_REPORT.md#manifest-signing). Windows uses the system PowerShell and .NET RSA verifier. The Ubuntu host uses OpenSSL. The slim application can use the existing cryptography package. No signing key is needed to update.
- `agent/desktop.py` and `agent/updates.py` use explicit checks and saved credentials. A source launch offers release notes only. The installed agent validates the authenticated peer, retrieves both installers, finishes the active cycle, checks profile ownership and state, snapshots settings and state, revalidates Setup and exits. On reopening it checks the saved profile and peer before resuming the prior running mode. An interrupted update offers repair. Keep the protected `upgrade-*` directories inside the profile for recovery. They contain signed copies and sensitive snapshots. They are never uploaded.
- `server/app.py` and `web/index.html`, `web/app.js` expose an administrator-only check via `POST /api/updates?preview=true|false`. The command is fixed text. No installation endpoint, shell execution, Docker access or new service is exposed to the web interface.
- `packaging/server/manage.py`, `upgrade.py`, `build.py`, `compose.yaml` and `packaging/release/components.json` integrate the host flow. The existing shell wrapper passes the new actions through. The host checks a signed previous bundle against the live image and records its directory before switching. A protected journal tracks preparation, offline backup, loopback validation, reopening and promotion. Recovery refuses mismatched instances or schemas and does not restore over later writes. If a candidate already opened, recovery checks the running target before completing promotion. See the [host instructions](../packaging/server/README.md#manual-signed-upgrades-from-012).
- Three README editions and the three UTF-8 catalogs cover operator guidance and interface strings. The build derives the host prompt catalog from the same translation files. Low-level system and manager diagnostics remain in English.

### First use and independent acceptance

1. Older installations have no discovery control. For the one-time trusted handover, use the existing authenticated installation procedure with the first update-capable packages once released. Close the older agent, retain its profile and verified installer, install for the same Windows account and reopen it. Start the server handover from a verified management directory as described in the host instructions. No unsigned bootstrap or trust-on-first-download exception is introduced.
2. On the next Windows release, use **Check for updates**. Choose **Yes** to proceed, **No** for release notes or **Cancel** to leave the current version alone. Finish Setup and reopen the agent. Confirm the saved language, startup choice, token, folder, last synchronized state and a normal cycle. Check failure, cancellation and repair with a disposable profile.
3. On Ubuntu, check in **Settings**, run the displayed command, press Enter for stable or enter `r` for RCs and confirm the exact tag with `y`. Verify HTTPS, authenticated compatibility, previous build identity, snapshot and data hashes. The pilot schedule below separates the first handover from the next update. Interruption tests remain automated. No routine manual manifest or digest handling is required after handover.

### Automated evidence and limits

Windows x64, Python 3.12.10, isolated profiles, synthetic data and local copies of public release assets. Test command prefix was `python -B -m pytest -q -p no:cacheprovider --tb=short -ra` with historical package checks and the verified portable Nginx enabled.

| Scope | Result |
|---|---|
| Original `tests` suite before adding the new module | 238/238 passed in 349.65 s. The first run passed 237. An existing simulated scheduler replaced the asyncio namespace. Importing the lock independently fixed initialization without changing the scheduler test. |
| Final focused run of `test_updates.py`, `test_locales.py`, `test_agent.py`, `test_web.py`, `test_server_package.py` and `test_distribution.py` | 164/164 passed in 69.09 s, including the 34 new cases. A prior combined run exposed a Tcl initialization error in the second Tk window test. The new GUI test now runs in its own process. |
| `tests/test_updates.py` after extending the agent sequence | 34/34 passed in 6.05 s. The counts above overlap. All 272 distinct cases passed across runs, not in a single final invocation. Historical installer assertions remain pinned to 0.1.0. The source compatibility assertion now expects Server 0.1.2, API 1, schema 2. |
| `python -I -B officebridge_i18n.py --check`, `node --check web/app.js`, `git diff --check` | 305 keys in each of en, ru and hy. JavaScript syntax and tracked whitespace checks passed. |

The real public manifests for Agent 0.1.0 RC1, Server 0.1.0 RC3 and Server 0.1.1 RC1 passed Windows RSA verification and independent OpenSSL checks. The matching local artifacts passed size and SHA-256 checks. Tampered certificate, manifest and signature were rejected. Both historical server archives also passed isolated extraction, internal checksum checks using Git for Windows coreutils and OCI identity checks. No signing material was generated.

Mocked GitHub responses covered selection across pages, stable and RC order, refusal of unsupported metadata, unsafe redirects, interruptions and altered payloads. A local TLS server checked administrator access and agent compatibility. Headless Edge exercised the settings panel. Tk exercised manual check and cancellation. Synthetic agent transitions from 0.1.2 RC1 to final to 0.1.3 RC1 retained profile bytes and the immediately preceding installer. Simulated server transitions from 0.1.2 to 0.1.3 to 0.1.4 selected 0.1.3 for recovery. Tests also covered interruption around reopening and refusal of unsafe recovery.

**Outstanding at the end of source testing.** The simulated candidate tests substitute the transport and signature boundary, executable launch and Docker operations. They do not prove an actual installation or container switch. No live GitHub discovery trial, new frozen executable, Inno Setup update, Ubuntu Docker execution or production trial was performed. Docker and a usable WSL environment were unavailable locally. The practical acceptance decisions below supersede the original rehearsal sequence. Review retained staging space and remove superseded material only after acceptance. No VPS, installed office agent, GitHub release or publishing workflow was changed.

## Windows update acceptance lab · 23 December 2026

**Accepted by the author and architect for the LAB 012 scenarios.** The private workstation lab lives outside Git under `%LOCALAPPDATA%\OBLab012`. The current user's test profile, share, TLS files, synthetic database and release feed are separate. No office endpoints or credentials are required. The server binds to loopback port 19443. The profile already contains a synthetic DPAPI-protected token, a dedicated CA file path and a three-second interval. The local TLS certificate is used directly without Windows trust changes. The test tools use the existing project Python environment. The installed executables are standalone.

### Candidates and boundaries

PyInstaller 6.22.3 and Inno Setup 7.1.1 produced three per-user laboratory installers. The existing RSA-3072 project key signed the exact manifest bytes. No new release key was generated. These EXEs do not have Authenticode signatures. The additional lab-specific filename and signed platform isolate the candidates from public packages. The production verifier rejected all three, and the lab verifier checked the original certificate pin, signature, size, SHA-256 and sidecar for each. The private source snapshots and signed manifests stay with the lab.

| Local candidate | Bytes | Installer SHA-256 |
|---|---:|---|
| 0.1.0 RC1 | 12,317,767 | `5720237d9f5e90840b179e7541d5df790d4126de6680ed4046bc11764b9111a8` |
| 0.1.2 RC1 | 12,364,951 | `e1aa09781dfcf11307827657fae8c234487da3412ce2c9b0fe4008207f5017cd` |
| 0.1.3 RC1 | 12,355,611 | `a57eb738505182675ae809834d557c744a08b9b44fe1ebac4b359d6ebd21c62b` |

The baseline uses the published 0.1.0 source revision `254272cfc07952295be0f07fe8ed06b3c150e4a4`. All three builds share a separate Inno AppId, executable, lock, profile, Start menu entry and HKCU Run value. The launcher title includes LAB 012. Lab copies restrict synchronization to the dedicated HTTPS origin and folder. The two newer copies use a local GitHub-shaped HTTPS feed. The 0.1.3 number only simulates the next candidate from the same development sources. It does not implement roadmap features. Lab manifest source identifiers describe local source inventories, not published commits. This setup does not validate an in-place replacement of the actual public installer under its production AppId.

### Readiness and manual steps

During preparation, a disposable copy passed the HTTPS feed check, stable exclusion, RC discovery, download and verification of current and next packages. Two consecutive runs of the check helper passed with synthetic bidirectional exchanges and a source sync worker. The prepared profile was still in its initial state at that point. Preparation did not run an installer or set a Run entry. The subsequent manual results are recorded below. No public release, office system or VPS was used.

1. Open the lab directory and run `1_SERVER.bat`. Keep it running. Run `2_INSTALL_010.bat` and finish Setup. Use `3_OPEN.bat` after each installation and work only with the LAB 012 window.
2. Select a language and the desired **lab** startup setting before starting synchronization. Keep those choices throughout. Run `4_CHECK.bat` after a successful cycle. Expect PASS. The first run establishes the reference. Later runs compare saved settings, decrypted token digest, Run value, ownership marker, checksummed state, revision and prior tree. Each run also exchanges two new synthetic files and verifies their bytes.
3. Close the lab agent, run `5_INSTALL_012.bat`, reopen, start synchronization and repeat CHECK. Confirm the settings remain unchanged.
4. Include release candidates, check for updates, choose Yes and cancel inside Setup. Reopen 0.1.2, decline repair to keep the current version, start and repeat CHECK. Repeat the update and complete Setup this time. Open 0.1.3 and confirm automatic resumption if it had been running. Repeat CHECK.
5. Close the lab agent. Run `6_RESTORE_012.bat` to reverify and launch the retained previous installer. Reopen, start and repeat CHECK. The helper does not replace the profile. Record results before changing startup settings. Disable lab startup if enabled, save, close the lab agent and stop the console with Ctrl+C. Keep the lab data for review.

### Manual acceptance results

The author and architect confirmed **five PASS results out of five** with no blocking findings.

| Checkpoint | Observed result |
|---|---|
| 1. Baseline | Agent 0.1.0 RC1 installed and completed initial synchronization. |
| 2. Installer handover | Installation was refused while the profile was busy. The retry succeeded and the standard installer upgraded 0.1.0 to 0.1.2. |
| 3. Cancellation | The agent discovered 0.1.3 RC1 in its interface. After cancellation, 0.1.2 remained usable. |
| 4. In-app update | The user initiated the 0.1.2 to 0.1.3 update from the agent. Synchronization resumed automatically when the updated agent was reopened. |
| 5. Rollback | The lab restore helper returned the installed agent from 0.1.3 to 0.1.2. |

The checks covered bidirectional file contents, saved settings including language, the DPAPI-protected token, the startup setting and continuity of synchronization state. One non-blocking issue remains in the lab script. When the profile is busy, the script prints a technical error instead of explaining how to close the agent and retry.

**Windows sign-in after restart.** The author confirmed that the startup checkbox remained selected through the restart. Agent 0.1.2 RC1 started automatically at Windows sign-in while the lab server was unavailable. Once the server started, the agent reconnected and resumed synchronization without intervention. The author then disabled startup, saved settings, closed the agent and stopped the server. At the next planned restart, confirm that the agent stays closed after sign-in.

**Limits.** The trials used isolated builds, a local HTTPS feed and synthetic data. The later public release and office installation are recorded separately below. The simulated 0.1.3 RC1 is unrelated to the WebDAV roadmap.

## Server pilot acceptance

The author selected the existing Ubuntu 24.04 Docker VPS for the initial handover. The agreed procedure below replaced the separate Ubuntu lab. The existing automated failure tests remain the evidence for failure handling. No failures were induced on pilot data.

1. Obtain separate approval for VPS access and the maintenance window. Check service coexistence, free space, the running 0.1.1 RC1 image, retained signed bundle, API generation 1 and schema 2. Follow [the signed manager preparation steps](../packaging/server/README.md#prepare-the-signed-manager) and agree on the rollback procedure.
2. Block client writes and record baseline file hashes, settings, users, token functionality, certificates and policies without logging secrets. Run the initial handover from the verified 0.1.2 RC1 directory using `sudo ./manage.sh upgrade`. Select RCs and confirm only the exact 0.1.1 RC1 to 0.1.2 RC1 transition. Use the manager's single verified offline OfficeBridge backup of data and configuration. Stop if verification fails.
3. Keep client access restricted through startup. Check image identity, database integrity, HTTPS, authenticated API compatibility, existing agent access and the baseline before resuming normal work. Record downtime and the result.
4. On failure keep writes blocked, preserve failed state and review the transition record with `manage.sh recover`. Return to the verified previous image and bundle only with compatible data. Restore the matching offline backup if needed. After writes resume, reconcile changes and obtain explicit approval before restoring any older data.
5. The administrator completed the subsequent upgrade to Server 0.1.3 RC1 with `sudo /opt/officebridge/current/manage.sh upgrade`, selected the RC channel and confirmed `server-v0.1.3-rc1`.

**Completed handover.** The signed manager upgraded Server 0.1.1 RC1 to 0.1.2 RC1. Client access was blocked for 119 seconds. One new verified offline backup covered data and configuration. Before reopening, the operator checked the running image, SQLite integrity and foreign keys, object hashes, configuration, users, sessions, agent token, recycle bin and audit history against the snapshot. HTTPS and authenticated compatibility checks confirmed API generation 1 and schema 2. The existing agent reconnected with its original token. The previous build was retained. No rollback was required.

## Pilot acceptance and remaining limits

**Published packages.** [Agent 0.1.2 RC1](https://github.com/Wagan/OfficeBridge/releases/tag/agent-v0.1.2-rc1) and [Server 0.1.2 RC1](https://github.com/Wagan/OfficeBridge/releases/tag/server-v0.1.2-rc1) are pre-releases from commit `0d98e35ae150185a6df4e0afc197cfce586b199f`. All 16 downloaded assets matched local files. The RSA-3072 manifest signatures and package SHA-256 digests passed verification. The shared discovery code found both releases with RCs enabled and excluded them from the stable channel.

**Office Windows Agent.** The author verified the installer, backed up the profile and upgraded the installed Agent from 0.1.0 RC1 to 0.1.2 RC1. The existing settings, token and shared folder were retained. Synchronization resumed without an observed bulk retransmission. The author confirmed that a new file from the office PC reached the server. These observations complete the agreed pilot scope.

**Remaining limits.** The office upgrade report did not separately confirm server-to-PC transfer, the startup preference or discovery through the installed agent UI. Bidirectional transfer was verified in LAB 012. The disabled-startup check remains open for the next planned lab restart and sign-in. The Windows installer has no Authenticode signature. Live server rollback and failure recovery were not exercised on pilot data.

**Subsequent update.** The [WebDAV pilot](STAGE_0_1_3_WEBDAV_PLAN.md#7-pilot-acceptance) confirmed the one-command server upgrade from 0.1.2 RC1 with one verified offline backup. The existing Agent 0.1.2 RC1 reconnected. Updating through the installed agent UI remains pending until a new agent release. The simulated LAB 012 build is separate from the published server candidate.
