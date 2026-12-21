# OfficeBridge v0.1 — Stage 3 · Comprehensive Local Testing

**Approved with clarifications · 21.12.2026**
Project author — Vagan Sarukhanov · Magnetoring LLC (Armenia)

Baseline — `944ac68a5b856eab1b5615bdd7bcbcc5966d0449`

Based on [Specification 1.2](SPECIFICATION.md), the [development plan](DEVELOPMENT_PLAN.md) and [project rules](../AGENTS.md). The baseline below is a static review. A1–A6 and M1–M3 are mandatory. Automate fixture creation, independent hash comparisons, resource sampling and result checks. Performance thresholds are preliminary. Document deviations and submit them for approval. Only automated and unattended work is authorized now. Keep production code unchanged and report defects separately.

## 1. Evidence at the checkpoint

The accepted suites grew from 22 to 33 to 62 to **95 cases**. These totals overlap. Counting parameter variants in [tests/](../tests/) gives the following inventory.

| Test module | Cases | Test module | Cases |
|---|---:|---|---:|
| [server](../tests/test_server.py) | 19 | [agent](../tests/test_agent.py) | 29 |
| [storage](../tests/test_storage.py) | 5 | [transfers](../tests/test_transfers.py) | 4 |
| [launcher](../tests/test_launcher.py) | 2 | [shutdown](../tests/test_shutdown.py) | 2 |
| [web](../tests/test_web.py) | 2 | [locales](../tests/test_locales.py) | 32 |

- [Stage 1](STAGE_1_REPORT.md) was accepted after browser checks of accounts, nested file operations, recovery from trash, logging and persistence after restart. Its original BLOB storage is historical.
- [Stage 1.1](STAGE_1_1_REPORT.md) verified migration, backup integrity, a trial rollback using the old storage module and subsequent manual operation after migration. The trial rollback did not launch the application.
- [Stage 2](STAGE_2_REPORT.md) recorded nine manual groups without critical defects, including exchange, conflicts, safe deletion and recovery. Follow-up checks compared both versions and hashes. Actual Windows sign-in was not tested.
- [Stage 2.1](STAGE_2_1_REPORT.md) recorded 95 passes, separate old/new agent-server checks in both directions and successful manual conflict and F5/Refresh retests. The original F5 cause remains unknown. The author approved the Armenian UI as examined. Actual Armenian keyboard input and exhaustive linguistic review remain unverified. Russian-layout Ctrl+A/C/V/X still failed manually despite simulated key tests. Shift+Insert works. The author accepted this **non-blocking** limitation and deferred further keyboard work.

## 2. Requirement coverage matrix

Test names below omit the `test_` prefix. **Covered** means retain the existing checks. **Partial** identifies the missing evidence. **Open** means no qualifying end-to-end result was found. IDs refer to the mandatory work below.

| Specification | Evidence already available | Assessment and remaining work |
|---|---|---|
| §§1–2, 5, 9 · one agent, one share, outbound HTTPS | Loopback fixtures, BAT startup, Edge, agent restart, DPAPI and single-instance lock | Partial · integrated use M1. Independent networks require Stage 4 |
| §§3.1, 6 · authentication, roles, revocation, secure secrets | `tls_and_login`, `roles_and_revocation`, `agent_token`, `agent_exchange_and_rotation`, `wrong_tls_and_revocation`, `initial_setup`, `dpapi_and_lock` | Partial · full permission matrix, expiry, TLS identity, revocation during writes A1 |
| §§3.1, 6 · containment and input validation | `paths` (12), `names` (7), `links`, `object_protection`, asset allowlist and corruption checks | Partial · junctions, nested access failures, protected paths and inert content A1–A2 |
| §§3.1, 4 · browser operations, trash, status and audit | `edge`, `independent_trash_items`, `trash_and_quota`, `audit_compatibility`, manual stages 1–2.1 | Covered for ordinary use · verify actors and outcomes under contention A3 |
| §§3.1, 9 · two-way integrity, renames, conflicts | `bidirectional_and_restart`, `conflict_and_replay`, `delete_and_edit`, `rename_and_trash`, directory rename, type collision and conflict quota tests | Covered for scripted cycles · concurrent clients and interrupted commits A3–A5 |
| §§3.1, 9 · confirmed state and deletion guards | `no_unsafe_deletion` (5), missing marker and state loss during scan | Partial · stale valid state, partial subtree scan, failed state replacement A2, A5 |
| §§3.1, 6, 9 · streaming and reconnection | Real upload TCP reset, injected first-block write failure, corrupted download, simulated lost reply, GUI retry | Partial · actual mid-download disconnect, late failures and automatic full retransmission A4 |
| §§3.1, 6 · crash consistency and cleanup | Ctrl+C, simulated WinError 10054, incomplete-write cleanup, replacement with an open handle | Open for abrupt process loss A5 |
| §§3.1, 6–7 · limits and capacity | Small quota including trash, 8 MiB server stream, 3 MiB agent transfer, simulated publish failure | Partial · production-size boundaries, physical or simulated disk exhaustion, many files and endurance A6, M2 |
| §6 · backup of data and configuration | Migration with trash, bad digest and failed switch, Stage 1.1 rollback rehearsal | Open for complete current-format restoration M3 |
| §§3.1, 4 · agent controls, interval and sign-in | `window_loop`, `autostart_mock`, manual settings, pause and retry | Partial · real sign-in, timing and startup without server M1 |
| §§4–4.1, 8–9 · languages, logs and workflow | 32 locale cases, Edge refresh ordering, independent validator, translator guide, manual acceptance | Covered within accepted scope · sample critical flows across languages M1 |
| §§5, 7–9 · production stack, installation, upgrades and cross-network operation | Windows source build and local compatibility evidence only | Later mandatory v0.1 gates below |

## 3. Mandatory local checks before v0.1

**Setup and common verdict.** After authorization, use disposable Windows accounts or VMs, fresh temporary directories outside Git, synthetic credentials and fixtures, verified local HTTPS and unused loopback ports. Isolate each fault run. Never use live or previous acceptance data, change host trust or fill a host disk. Record build, OS, CPU, RAM, free space, limits and interval. Keep secrets and raw profiles out of reports.

Keep all 95 cases unchanged as the regression baseline. Run `python -B -m pytest -q -p no:cacheprovider --tb=short` and `python officebridge_i18n.py --check` in the prepared environment. Separate the original 95 from additions. Reuse fixtures and apply new checks only to the gaps.

For each mutation series, independently compare relative paths, types, sizes and SHA-256 against a known manifest on disk, in the API and in downloaded bytes. Check trash separately. Validate the state checksum, tree, IDs and revision after convergence. Require zero missing or unexpected versions, unauthorized changes, partial publications or unsafe deletions. After small fault cases stabilize, require convergence within three completed retry cycles and two further idle cycles without a tree revision change or duplicate. A heartbeat alone is insufficient.

### Additional automated scenarios

| ID | Exercise | Required result |
|---|---|---|
| A1 | Cross anonymous, user, admin, valid and revoked agent with each API operation, including download, restore, purge, account control, heartbeat and audit visibility. Use valid fixtures. Check expired sessions, wrong-host and expired certificates, revocation during a paused upload, nested links to an external sentinel and inert files. | All permitted requests succeed. Denied requests return the expected 401/403 or TLS rejection. No forbidden metadata, credentials in logs, external reads/writes, command execution or revoked upload commit. Confirm public assets and locales remain public. |
| A2 | Deny a deep subtree after a partial scan. Change a file during hashing. Pair a saved state with a replaced root, mismatched marker or rolled-back server revision. Interrupt writing the confirmed state. | No deletion based on uncertain absence, no unverified state advancement. Recover by safe merge or explicit error until access returns. Validate the surviving and restored copies. |
| A3 | Run 10 synchronized rounds with two independent user sessions and the agent. Race same-revision replacements, rename vs trash, restore vs create, and independent uploads. Hold a download open across replacement. | One winner per conflicting revision. Stale or busy writes return 409/429. Refresh and retry independent writes only. No silent overwrite, mixed download or SQLite lock failure. Check revision increments, correct audit actor, action and target for each committed mutation. |
| A4 | Use a test-only loopback transport that cuts the connection without terminating TLS. Interrupt agent upload and download at 25% and 90% of a 16 MiB replacement. Drop one reply after commit. Observe the running retry loop. | Record bytes before interruption. Old verified content survives incomplete transfers. Retry starts at byte zero and transfers the full payload. A committed write with lost acknowledgement converges exactly once. No manual restart or premature success. |
| A5 | Stop only the disposable child process at observed boundaries. Server during staging, after object rename before SQLite commit and after commit before reply. Agent during download, between local archive and rename, and immediately before state replacement. Restart against the same test data. | SQLite integrity returns `ok`, foreign-key violations and missing references equal zero. Recover old or committed content at each boundary. No stale lock, partial file in the share or remaining server `.part` after restart. Reconcile object references and private temporary files. Report unexplained or accumulating orphans separately. |
| A6 | Test 32 MiB default and 128 MiB configured maximum at limit −1 byte, exact limit and +1 byte. Use an agent and browser for boundary transfers. Exercise exact quota and one byte over with trash, old object and incoming replacement. Inject write/flush failures, use only isolated disposable test volumes for exhaustion, or simulate disk-full errors on both sides and document the limitation if dedicated volumes are unavailable. | Valid files match hashes. Over-limit requests return 413. A full disk causes a visible failure without loss or false confirmation. Verify cleanup, quota accounting, retry after freeing space and successful subsequent writes. Never count the application quota as physical free space. |

### Manual and instrumented trials

1. **M1 — Real Windows sign-in and integrated UI.** Use a dedicated test account with its normal isolated profile. A BAT-only `LOCALAPPDATA` override does not persist at sign-in. Enable startup there, sign out and back in with the server offline, then start the test server. Require one agent, automatic recovery using the saved token and no inbound agent listener. Disable startup and repeat sign-in, expecting zero launches. Measure three idle waits at 10 and 5 seconds from cycle completion to next start, within ±2 seconds. Rotate English, Russian and Armenian across sign-in, exchange, conflict, restore and recovery. Check status and log identity in the GUI and native Edge without request interception.
2. **M2 — Scale and endurance.** Seed 1,000 files of 1–64 KiB in 50 nested directories including repeated basenames. Time initial convergence and a 100-file change batch. Proposed limits are 30 and 10 minutes respectively. Run two continuous hours at the default interval with two browser users, one change every five minutes and two planned outages. Sample CPU, private bytes, handles, disk use, cycle times and errors every minute. Require no hang, unexpected exit, duplicate or unhandled error. Compare equal-load idle medians after warm-up and in the final 30 minutes. Proposed per-process growth limits are 50 MiB private bytes and 20 handles for server and agent. Account for intended trash and base copies. Record peaks and investigate sustained growth.
3. **M3 — Full restore.** Stop both components after a confirmed cycle. Back up the database, objects, configuration, TLS pair, agent profile, share and hidden metadata with restricted access. Include blocked and active accounts, trash, conflict copies and logs. Verify a manifest before opening a fresh isolated restoration. Reject an incomplete copy before startup. Use the same test Windows identity for DPAPI. Compare all records and hashes at the snapshot point, SQLite checks and certificate fingerprint. Launch both components, verify sign-in, denied access, token/heartbeat, trash restore and a new two-way edit. A changed root identity must trigger safe reconciliation. Require zero lost snapshot items. Record elapsed recovery time.

## 4. Decision and deferrals

Stage 3 requires 95/95 baseline passes, all mandatory additions passed, no unexplained failures or skipped mandatory scenarios and zero unresolved blocking defects. Record expected vs actual results, measurements and sanitized evidence per ID. A missing environment is a pending check. Refer threshold exceptions and newly discovered limitations to the author and architect before acceptance.

**Still required before v0.1 release, outside Stage 3.** Stage 3.1 covers installation, signed or otherwise authenticated updates, compatibility, backup and rollback. Stage 4 requires separate approval for deployment, coexistence on the specified VPS resources and exchange across independent networks with matching hashes and recovery after disconnection. Local loopback cannot certify those requirements.

**Optional follow-up.** Move runs longer than two hours to pilot operation. Defer 10,000-file stress, additional browser and Windows combinations, exhaustive Armenian linguistic review, physical Armenian keyboard checks and the accepted Russian shortcut issue. Printing and multi-agent operation are outside v0.1. Wait for the author before interactive acceptance or Stage 3.1.
