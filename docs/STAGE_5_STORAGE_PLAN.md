# OfficeBridge v0.1.1 · Stage 5S — Storage and Recycle Bin Management

**Approved server scope.** [Development plan](DEVELOPMENT_PLAN.md#preliminary-roadmap-after-v01) uses 5S for this maintenance release. [Specification 1.2](SPECIFICATION.md) keeps Stage 5 for v0.2 PDF printing. The baseline is Server 0.1.0 RC3 and installed Agent 0.1.0 RC1. Ship the server independently. The Windows agent remains at 0.1.0. Local controls are deferred to a separate task. The initial implementation was local. The owner subsequently approved the internal RC1 build and pilot upgrade recorded below.

## Baseline before 0.1.1

- `server/store.py` groups a deleted tree under one root ID in `entries.trash`. Independently deleted descendants retain their own group. There is no deletion time. Neither `modified` nor the rolling 2,000-event log reliably dates a deletion.
- `server/app.py` exposes active entries and only trash roots to browsers. Agents see active entries only. Administrators can permanently delete one root by confirming its name. The transaction detaches independent groups, tracks objects and records an event before physical disposal. `server/objects.py` handles pending receipts and crash recovery separately.
- `agent/office_sync.py` uses `.officebridge/Корзина` for archived files and saved base versions. Some copies exist only during replacement. Random or derived container names and file timestamps cannot reconstruct original paths or deletion times.

## Server policy and accounting

| External setting | Initial default | Meaning |
|---|---:|---|
| `OFFICEBRIDGE_TRASH_MB` | 1024 | Soft capacity in MiB within the existing quota |
| `OFFICEBRIDGE_TRASH_DAYS` | 30 | Elapsed 24-hour periods since deletion, UTC |
| `OFFICEBRIDGE_TRASH_AUTO` | 1 fresh, 0 on upgrade | Enable hourly cleanup with 1 or disable it with 0 |

Seed SQLite settings once from the environment. Fresh source installs and the fresh Compose example enable cleanup. An older Compose environment without the switch defaults to off. **A Schema 1 upgrade always disables cleanup**, even with an explicit environment value of 1. Only a subsequent administrator decision enables it. Existing settings survive restarts. Accept 1–9 decimal digits for positive MiB and days and 0 or 1 for the switch. Validate the package environment before stopping a service.

The administrator uses the Recycle bin tab to review and save limits and confirm automatic deletion. `POST /api/trash_policy` accepts decimal strings `mb`, `days` and `auto`. Store the policy, revision change and audit event together. Use the existing authenticated session and revision check. The next hourly pass reads the current values without a restart. Keep the 5 GiB operational quota and 128 MiB file limit. Moving files into the bin remains possible at full quota.

Extend authenticated `GET /api/state` with working, trash, reserved and available byte counts. Sum file sizes by trash membership in SQLite, including nested files exactly once. Preserve `used = working + trash + reserved` and `available = max(0, quota - used)`. Reserved covers quarantine and unreferenced objects. Keep failed disposals charged until confirmed removed. Exclude in-flight uploads from permanent totals. Label available quota separately from physical disk space. Keep disk capacity checks independent.

In the existing web summary show all four amounts and the highest warning reached at **80%, 90% or 100%**, comparing integer bytes before rounding. Refresh with state, lower or clear the warning after space is reclaimed and avoid repeated dialogs. Ordinary deletion and restoration reclassify bytes without freeing quota. Retain the current upload checks and rejection behavior. Localize new messages, confirmations and audit labels in English, Russian and Armenian.

## Deletion and recovery

1. Add nullable `deleted_at` on trash roots. Set it in the trash transaction, clear on restore and reset on re-deletion. Preserve independently deleted children. Protect legacy roots with unknown dates from both automatic rules. Show their size and allow explicit restore or confirmed manual deletion. Report when protected data prevents meeting the cap.
2. Run one task in the existing FastAPI lifespan under the server installation lock. First run after one hour, then hourly, with no overlapping runs. Stop cleanly at shutdown. When disabled, skip both automatic rules. Never purge during startup, migration or upload admission.
3. Purge expired roots first, then the oldest remaining eligible groups until trash is at or below capacity. Order by deletion time and root ID. Include expired empty folders. Skip zero-byte groups for size pressure. A tree is one restoration unit, so pressure can remove a whole tree before 30 days. Explain this in the UI. Do not silently empty a bin when eligibility or accounting is uncertain.
4. Reuse the existing single-root purge logic for manual and scheduled actions. Keep name confirmation and add administrator-only **Empty bin** with a preview of root count, bytes and irreversible scope. Require explicit confirmation and a matching state revision. Reject ordinary users and agent tokens. Process only the confirmed set. Stop on concurrent changes and report partial completion.
5. In short serialized transactions recheck eligibility, membership, references and revision, preserve independent groups, track exact object keys, remove metadata, advance revision and append an event atomically. Use bounded batches and yield between them. Skip active transfers and retry conflicts on a later pass. Record UTC time, actor, reason, root ID/name, file count and bytes per group using existing event fields and stable action IDs. Keep the existing audit retention bound.
6. Dispose of tracked objects only after commit. On failure retain the receipt, report deferred disposal separately from logical deletion and stop the pass. Reuse crash recovery. Never sweep paths or follow links. Quarantine, pending recovery material, backups and recovered files are outside both manual and automatic bin cleanup.

## Deferred task · Windows agent

Add a local bin view in `agent/desktop.py` with count, bytes, inspection, restore by verified copy and explicit removal of selected items. No automatic local purge or remote wipe. Use the existing profile lock, paused worker, verified root identity and ownership marker. Keep the physical directory name across languages. Never touch `base`, `recovered`, staging, synchronization state or unknown containers.

For new retained copies record relative path, container, time, size and SHA-256 in the private profile after the operation completes. Do not index temporary replacements. Treat missing, stale or ambiguous records and legacy copies as protected. Permit safe export to a user-selected destination without overwriting existing files. Never infer a destination from a hash. Restoring to the share may upload the file on resume. Require confirmation and a distinct name on collision. Preserve the bin copy until separately confirmed removal. Revalidate paths, file identity and digest before removal, require a verified surviving copy and log the result locally. Refuse links, unavailable roots and incomplete scans.

## Upgrade and acceptance order

1. **Migration and accounting.** Use schema 2 with an explicit transactional migration from schema 1. Update launcher, manager, backup checks and compatibility metadata together. Verify a locked full backup before migration. Preserve IDs, hashes, active and deleted trees, credentials, events, settings, TLS and revision. Test on an isolated synthetic rc3 installation. Verify repeat migration safety and restore the matching schema-1 snapshot with rc3 before allowing new writes. After new writes, reconcile them before rollback.
2. **Web and server controls.** Keep API generation 1 and existing response fields, routes and revision checks. Verify exact byte totals, thresholds just below, at and above each boundary, disabled cleanup, hour and age boundaries with a controlled clock, tied timestamps, nested independent deletions, over-limit groups, protected legacy data, permissions, stale confirmations and audit entries.
3. **Reliability and compatibility.** Interrupt cleanup before and after commit, simulate failed unlink, full disk, restart and concurrent restore/upload. Require no lost live objects or double accounting. Compare protected content by SHA-256. Exercise unchanged Agent 0.1.0 against the upgraded server, including retries, conflicts and no spurious deletions. Reserve the reverse pairing for the deferred agent task.
4. **Release gates.** Retain all 217 regression scenarios and historical artifact checks. Add targeted tests and three-language checks. Obtain separate approval for packaging, production migration and pilot cleanup. Verify safe export, collisions, lost metadata, interrupted replacements and unique copies separately when local controls are implemented.

## Offline upgrade paths

- For a stopped source installation with file-backed data, run `python -m server.migrate <data-directory> --schema2` in the project environment. This checks the installation lock, creates and verifies a sibling snapshot including empty directories and upgrades the database in one transaction. Schema 0 denotes an older unversioned source installation. Convert legacy BLOB storage separately first.
- The package manager accepts schema 1 only as an update source. It stops the service, verifies the locked data and configuration backup, rechecks image identity and runs a one-off migration before normal startup. Direct startup requires schema 2. Rollback across schema versions requires the matching snapshot and configuration. Do not start rc3 against schema 2.

## Local verification · 22 December 2026

- Windows, Python 3.12.10, isolated synthetic profiles. The regression baseline passed 217/217. The expanded run passed 238/238 in 351.73 seconds using `python -B -m pytest -q -p no:cacheprovider --tb=short -ra tests` with historical package checks and portable Nginx enabled. A focused run of `test_recycle.py`, `test_web.py`, `test_locales.py` and `test_server.py` passed 72/72 after adding the protected byte total. Counts overlap. `python -I -B officebridge_i18n.py --check` validated 284 keys per language.
- Automated Edge checks covered policy changes, language switching, confirmation and cancellation. The scheduler used a controlled clock. Failure injection covered interrupted transactions, failed backup writes, deferred disposal and recovery. No hour-long wall-clock trial was performed.
- A separate isolated exercise used source from the server rc3 and agent rc1 tags. The first restore exposed missing empty directories in source backups. After correcting that copy step, migration, bidirectional exchange with Agent 0.1.0, restoration of an undated entry and startup of rc3 against its matching backup passed. The agent installer was unchanged. Container lifecycle calls were simulated. No 0.1.1 distribution, live upgrade or manual acceptance was performed.

## Pilot upgrade

**23 December 2026.** The owner authorized an immediate maintenance window after notification. The internal Server 0.1.1 RC1 candidate replaced 0.1.0 rc3 on the pilot VPS. The owner subsequently authorized a GitHub pre-release of this exact archive. No Windows agent update was required.

| Artifact | Verified value |
|---|---|
| Archive | `dist/release/OfficeBridge-Server-0.1.1-rc1-linux-amd64.tar.gz` |
| Bytes | 53,340,718 |
| SHA-256 | `a34ee82e7bf45fdd09a5d7d54d7dcad4d4b1a1f195c0d9d690de19739e8f0836` |
| OCI manifest | `sha256:2f713f78c328da7695b5bcfeb01bda13fe0d0bb9662da1089b469e09089edb34` |
| Image configuration | `sha256:22b15d09a331f3f135eef53694fae66ee791b11dd004ac09f723cc048cf9e42e` |

- Built with `python -I -B packaging/server/build.py`. Checked the 16 project payload files against the local workspace, the internal checksums and the OCI identity chain. Verified the transferred archive against the locally computed SHA-256 over authenticated SSH. At the time of the pilot upgrade the internal build had no signed release manifest. Prior artifacts and checksums were preserved.
- Verified available space, rc3 recovery image and both managers' preflight checks. The target manager ran its normal update with an additional in-memory check between migration and startup. It stopped the service, verified a full locked snapshot of application data and configuration, and migrated SQLite from schema 1 to 2. No installed scripts were edited.
- Before reopening access, compared all original columns of users, sessions, settings including the agent token, entries, events and SQLite sequences with the snapshot. Verified integrity, foreign keys, certificates, configuration and all stored objects. All legacy deletion dates remained unknown. No rollback was needed. Retain the protected snapshot and matching rc3 configuration for recovery. Reconcile later writes before any future restore.
- Verified the HTTPS sign-in page and bin controls in the delivered HTML, anonymous state refusal, authenticated administrator login, compatibility API and logout. The running container retained API generation 1, 5,120 MiB quota, 128 MiB file limit, 600-second total and 60-second idle upload deadlines. Automatic cleanup remained disabled with a 1,024 MiB bin limit and 30-day retention.
- Active and trashed byte totals matched independent SQLite sums. Reserved and available bytes reconciled with quota. All pre-existing bin roots remained protected. The existing agent heartbeat advanced without intervention. After reconnection, all file metadata and object digests, quarantine, accounts, configuration and settings except heartbeat matched the snapshot. No permanent deletion, live write trial, large transfer or network infrastructure retest was performed.

## Pilot acceptance and pre-release

The author and architect approved the upgrade and the visual review of the web interface. They confirmed that automatic cleanup was enabled for the pilot after migration. The upgrade itself always leaves automatic cleanup off until an administrator explicitly enables it. Entries without reliable deletion dates remain protected from both automatic rules. This acceptance does not certify a specific live purge or complete stable release acceptance.

The [Server 0.1.1 RC1 pre-release](https://github.com/Wagan/OfficeBridge/releases/tag/server-v0.1.1-rc1) uses the unchanged archive identified above. The tag records the source corresponding to the packaged files. Verify the detached manifest with the existing [OfficeBridge signing identity](STAGE_3_1_REPORT.md#manifest-signing). The 238 tests refer to the accepted local run. No functional tests were repeated for publication.
