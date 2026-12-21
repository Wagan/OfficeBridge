# OfficeBridge v0.1 — Stage 3 · Comprehensive Local Testing

21.12.2026 · [Approved plan](STAGE_3_PLAN.md) · [Manual acceptance instructions](STAGE_3_MANUAL.md)

Project author — Vagan Sarukhanov · Magnetoring LLC (Armenia)

**Accepted with agreed limitations.** The original run identified six cleanup failures. The author authorized D1–D3 corrections and accepted the preliminary performance criteria. All 147 automated tests passed in the [retest](#a5-corrections-and-retest). See [manual results and limitations](#manual-results-and-limitations) for the final decision.

## Original scope and reproducibility

Checkpoint `944ac68a5b856eab1b5615bdd7bcbcc5966d0449`. Windows 11 Enterprise LTSC, 16 logical processors, about 32 GiB RAM, Python 3.12.10, existing virtual environment, Edge and Playwright. Temporary synthetic databases, shares, credentials, certificates and local profiles were used. TLS verification remained on. No production database, real clipboard, persistent trust, registry startup registration, additional accounts, installed software, deployment or installation tests were used. The existing keyboard regression uses a disposable desktop and substitutes both Tk clipboard paths. The accepted Russian-layout limitation remains unchanged.

Use a prepared, isolated Windows environment. Run from the repository root with the project virtual environment active and bytecode generation disabled. The long run is separate from pytest.

```powershell
python -B officebridge_i18n.py --check
python -B -m pytest -q -p no:cacheprovider --tb=short -r f -s
python -B -u tests/stage3_soak.py
```

All **95 original cases passed unchanged** in a separate run (48.42 s). The language check found three catalogs with 253 keys each. Dependency consistency and JavaScript syntax checks passed.

The combined run finished in **268.90 seconds, 125 passed and 6 failed out of 131**. All failures were new A5 cleanup assertions. Of 36 new cases, 30 passed. No skips or expected-failure markers were used. M2 is timed separately. The measured timings include local harness overhead and overlap with M2.

| Suite | Passed | Failed |
|---|---:|---:|
| Original regression cases | 95 | 0 |
| A1 · permissions and containment | 5 | 0 |
| A2 · state | 5 | 0 |
| A3 · concurrent operations | 2 | 0 |
| A4 · disconnected transfers | 5 | 0 |
| A5 · process exits and no-crash control | 1 | 6 |
| A6 · limits, disk errors and transfers | 9 | 0 |
| M1 · automated subset | 2 | 0 |
| M3 · restoration | 1 | 0 |

## A1–A6 results

| Group | Evidence and observations |
|---|---|
| A1 · permissions and containment | Exercised anonymous, administrator, ordinary user, valid and revoked agent operations with real sessions, including file access, trash, restore, purge, account and token administration, audit visibility and heartbeat. Expired sessions were rejected. Both revocations during a staged upload prevented publication. Wrong-host and expired-certificate handshakes failed. A nested junction stopped the scan without exporting the sentinel. An inert BAT fixture transferred as data. The sampled audit data contained no test credentials. |
| A2 · state | Deep scan denial, mutation during hashing, replaced owner marker, simulated revision rollback and failed atomic state replacement all preserved the other side. The tree and confirmed state converged after recovery. Two idle cycles left the revision stable. |
| A3 · concurrent operations | Ten rounds, each with simultaneous same-revision replacements, rename vs trash, restore vs create, and independent uploads. Two user sessions and a bearer client exercised the shared API. Of 100 initial operations, 40 succeeded, 22 returned HTTP 409 and 38 returned HTTP 429. Each race had exactly one winner. Independent retries succeeded with fresh revisions. Audit actors, actions and targets were checked. An open 8 MiB download returned the old bytes while a second user replaced the object. The next download returned the new bytes. |
| A4 · disconnected transfers | A loopback relay cut encrypted TCP traffic at approximately 25% and 90% of a 16 MiB replacement in each direction. The agent's worker loop retried without user intervention. The last confirmed state stayed intact on failure. Four retries transferred all 16,777,216 bytes from the beginning. A fifth case dropped the reply after sending the complete upload. The committed object was recognized without another upload. All five reached one new revision and two stable cycles. |
| A5 · abrupt exits | The harness exited only its own test child at each selected point, twice per point, without running application cleanup. On every restart SQLite integrity and foreign keys passed, all referenced objects existed, profile locking worked and the expected bytes and state converged. Staging cleanup succeeded. The failures below concern residue after recovery. |
| A6 · size, quota and storage | Tested 32 and 128 MiB at one byte below, exactly at and one byte above the configured limit. Agent round trips verified both accepted sizes and 413 on oversize. Edge uploads verified the two accepted sizes and rejected oversize before sending. With a 1,024-byte quota, 192 bytes in trash and 128 bytes active, a 705-byte replacement failed and 704 bytes succeeded. Filling the remaining allowance exactly succeeded and another byte failed. |

| A6 elapsed seconds | Limit −1 byte | Exact limit |
|---|---:|---:|
| Agent upload and recovery download, 32 MiB | 0.55 | 0.55 |
| Agent upload and recovery download, 128 MiB | 1.64 | 1.69 |
| Intercepted Edge upload, 32 MiB | 1.92 | 2.05 |
| Intercepted Edge upload, 128 MiB | 7.73 | 8.44 |

The agent test deliberately removed the local copy and its synthetic baseline to exercise a full recovery download. The 32 MiB Edge save and hash check took 4.27 seconds. The A4 relay forwarded 4,196,972 and 15,105,642 encrypted client bytes before dropping uploads and 4,197,987 and 15,109,731 encrypted server bytes before dropping downloads. Wire totals include TLS overhead. Socket buffering can let the sender produce more bytes than the relay forwards.

**Disk simulation.** No dedicated bounded disposable volume was available. No host disk was filled. Controlled ENOSPC injection at write and fsync on each side produced an explicit storage error (server HTTP 503 or the agent's disk message), intact previous contents, no premature confirmation and a successful retry. This does not certify actual filesystem exhaustion, SQLite journal exhaustion or physical power loss.

**Browser scope.** Playwright forwarded requests through HTTPX with explicit certificate verification. Edge saved and hashed the 32 MiB download. A separate attempt at 128 MiB ended with `TargetClosedError` while the test bridge supplied the response. A synthetic 128 MiB response with no OfficeBridge server reproduced the same error. A compressed synthetic control delivered encoded bytes and could not validate the intended download. These controls do not establish an application defect. The repeatable suite checks browser uploads at both limits, browser saving at 32 MiB and unmodified agent downloads at both limits. The automated run did not verify native Edge saving at 128 MiB. The subsequent manual check succeeded. No TLS exceptions were added during automation.

## Original defects and proposals

These are proposed severity ratings. The observed residues are confined to the test storage and profiles. No automatic cleanup of existing installations is proposed without a separately reviewed recovery procedure.

| Finding and failing tests in `test_stage3_recovery.py` | Reproduction and impact | Proposed correction |
|---|---|---|
| D1 · high, release blocker recommended · `test_a5_server_exit[published]` and `[committed]` | Exit after final rename but before SQLite commit left one extra 1 MiB object each time. Exit after commit but before the old object was discarded left the former 8-byte and then 1 MiB objects. Startup clears matching `.part` files only. Unreferenced payloads consume physical disk outside database quota accounting and may retain obsolete content. | Under exclusive startup ownership, verify database integrity, enumerate all references including trash and check the object directory safely. Quarantine strictly recognized unreferenced objects for review. Refuse ambiguous cleanup if the database or paths are unsafe. Bound retention and include deferred cleanup in capacity reporting. |
| D2 · medium, fix before release recommended · `test_a5_agent_exit[download]`, `[archive]`, `[saving]` | Termination left one more file per run. Each interrupted download left 256 KiB. Each exit between archiving and installing the download left 1 MiB. Before state replacement each exit left a 591-byte staged state file. The archive case also had four local trash files after two exits. Recovery may retain both the archived copy and the confirmed base. | Give new staging files a dedicated, identifiable location. After taking the profile lock, verify folder ownership and state, recover any unique version first, then clean only proven abandoned staging files. Reconcile archived and base copies by identity and digest. Preserve user trash and unknown files. |
| D3 · low · `test_a5_normal_replacements` | Ten successful remote replacements with no crash left ten empty directories in the local recycle bin after an idle cycle. The old file is unlinked after replacement but its freshly created container remains. | Remove just the now-empty container created for that operation. Preserve nonempty folders. Include a repeated replacement and concurrent-edit check. |

The original recommendation was to repeat D1–D3 with at least two forced exits at each boundary, the ten-replacement control, idle cycles and independent checks of current and recoverable content. No fault injection modified production source.

## M1–M3

**M1 · automated scope.** A hidden Tk process used a simulated positive startup setting with the real `--auto` path and a synthetic DPAPI profile. The server was initially unreachable through the relay. The application retried, recovered and retained the token. Status and recovery entries rendered in all three languages. Measured waits were 10.000, 10.016 and 10.000 seconds, then 5.015, 5.000 and 5.000 seconds, all within ±2 seconds. A separate regular-user Edge session exercised exchange in English, conflict creation in Russian and trash/restore in Armenian against the agent, including byte and audit checks. Actual sign-out, automatic launch exactly once, listener inspection, disabling startup and signing in again were deferred to Stage 3.1. The profile override in the test BAT file cannot establish this behavior.

**M2 · scale and endurance.** **Passed the proposed local thresholds.** A first pilot exposed a wrong Windows memory counter offset in the test harness. That pilot was stopped and excluded. After correcting the counter, a fresh run completed 7,200.828 seconds of continuous observation after seeding and the change batch. The trial ran in parallel with other local tests. No time compression was used.

- A fixed seed produced 1,000 files of 1–64 KiB with repeated basenames in 50 directories (10 parents and 40 children). Initial synchronization took 48.03 s of cycle time and 48.75 s wall time against a preliminary 30-minute threshold. The 100-file batch took 7.81 s in the cycle and 17.48 s including the scheduled wait against a 10-minute threshold.
- Two independent signed-in Edge sessions refreshed every minute. A separate process ran the agent synchronization engine with a 10-second wait after each cycle. The harness applied 24 local edits at five-minute intervals. The revision advanced from 1,150 to 1,174. Two one-minute interruptions of the agent's loopback connection at minutes 35 and 75 produced six transport failures each. Both recovered without intervention. The server and browsers stayed online.
- Of 659 observed cycles, 647 succeeded and 12 reported the planned connection failures. Median duration was 0.906 s and maximum was 10.187 s, excluding the scheduled wait. No other error, unexpected exit, duplicate or stalled recovery was observed. The final independent comparison checked paths, types, sizes, SHA-256, IDs, confirmed state and all 1,000 downloaded byte sequences. The test tree occupied 98,856,252–98,860,419 logical bytes, a range of 4,167 bytes including metadata and base copies. This is not a measurement of allocated disk blocks.

| Process | Private MiB, early → late median | Change | Peak MiB | Handles, early → late median | Change | Peak handles | CPU seconds |
|---|---:|---:|---:|---:|---:|---:|---:|
| Server | 55.580 → 56.045 | +0.465 | 70.72 | 193 → 193 | 0 | 196 | 43.17 |
| Agent | 57.445 → 58.205 | +0.760 | 63.89 | 213.5 → 214 | +0.5 | 265 | 546.25 |

Samples were taken at minutes 0–120 inclusive. Medians use comparable quiet samples three and four minutes after each edit in minutes 10–39 and 90–119. Peaks are sampled maxima. Neither process exceeded the preliminary median growth thresholds of 50 MiB and 20 handles. No performance exception is requested. The measurements cover the server interpreter and agent engine, excluding the browser, GUI and test controller. They do not predict performance on the minimum VPS configuration or over a public network.

**M3 · isolated restore.** Stopped both components at a confirmed snapshot. The protected trial copy included the database, objects, configuration, local TLS pair, DPAPI settings, share, confirmed state, base copies and trash. The harness rejected a missing object before startup. After restoring the object, the full manifest matched, including the database bytes, and SQLite checks and every referenced digest passed. The test reopened the copied installation at the original loopback origin under the same Windows identity with the folder and certificate paths relocated. The new root caused a safe merge. The active user signed in, the blocked account was denied, the restored agent token worked and the original revision survived reconciliation. Both conflict copies, an empty file, trash restoration and new bidirectional edits were verified. Source and backup remained unchanged. The small synthetic copy, negative control, restart and restored exchange took 2.28 seconds. This is a same-user recovery rehearsal. Cross-machine DPAPI portability is not assumed.

## A5 corrections and retest

The corrective run uses fresh synthetic stores, temporary profiles and loopback TLS. No prior installations or test stores were started for cleanup. The original 131 cases and assertions remain intact. No dependency, protocol, authentication or database schema change was required.

**D1 — server.** `server/__main__.py` holds a nonblocking data-directory lock throughout startup and service, including uploads outside transactions. `server/store.py` checks the existing schema, SQLite integrity and foreign keys before cleanup under an exclusive transaction. `server/objects.py` checks every live and trashed reference, file type, size and SHA-256. Startup now reads all referenced content, so its cost scales with stored bytes. `server/app.py` records upload, replacement and purge intents outside the object directory in `pending/`. A published orphan needs a matching key and SHA-256 receipt. A nonempty partial needs a staging receipt. Empty legacy staging names are retained in quarantine. Unrecognized regular payloads remain in place and count against capacity. Unsafe links, inconsistent references and destination collisions stop startup.

Same-volume renames put recoverable bytes in `quarantine/` before retiring receipts. Restarts count existing contents and resume unfinished moves. The selected ceiling is 128 items and at most the configured storage quota in logical bytes. Overflow stops startup without evicting data. The API reports held and unclassified object bytes in `used` and subtracts them from upload capacity. This reservation is calculated at startup. Keep the whole data directory in offline backups. If review is required, stop the server, back up the directory, verify references and hashes and retain an independent protected copy of any unique content before an administrator relocates reviewed items. No automatic expiry or permanent quarantine deletion was introduced.

**D2 — agent.** `agent/windows.py` verifies that the process holds the profile lock. `agent/office_sync.py` pairs random staging names with private profile receipts scoped to origin, state path, folder identity and owner marker. Each receipt binds a file identity and expected digest. Recovery runs after successful reconciliation and state publication. It checks ownership again, removes confirmed state staging or a proven byte-for-byte copy or prefix of a verified active base, and moves divergent bytes to a sibling `recovered/` directory without overwriting existing files. This is under the private share metadata or the profile. Review retained files manually. Unidentified legacy files and files without a matching receipt are left alone. An interruption before receipt creation can leave an unidentified empty file. No recycle-bin sweep runs.

**D3 — replacement.** Only the operation's own container is eligible for a nonrecursive directory removal after replacement or rollback. The agent checks container identity and the archived digest. A late edit is retained and a sibling prevents directory removal.

The new [recovery tests](../tests/test_stage3_cleanup.py) interrupt two successive quarantine moves, two verified-prefix removals and two unique-file recoveries using abrupt child-process exits. They check repeated startup, live downloads, trash restoration, quota rejection by one byte, competing startup, untracked data, wrong ownership, hard links, junctions, unsafe keys, missing and corrupt databases, foreign keys, digest mismatch, destination collisions, both retention limits, late edits and unrelated empty or nonempty folders. These are process crashes on local Windows storage. Power loss, hostile concurrent modification of protected directories and physical disk failure were not simulated.

### Results after D1–D3 corrections

| Check | Result |
|---|---|
| Before corrections | 125/131 passed, six A5 failures, 268.90 s |
| Original suite after corrections | 131/131 passed, including the 95 earlier regressions |
| Original A5 subset | 7/7 passed, including all six prior failures. Each forced-exit scenario ran twice. Ten successful replacements left zero empty operation folders. |
| Additional recovery and safety cases | 16/16 passed |
| Combined final run | **147/147 passed in 286.88 s**, zero failures or skips |
| M3 repeat within the combined run | Passed. Pytest measured 5.37 s for the full test call, including setup inside the test. This differs in scope from the original 2.28 s copy-through-exchange measurement. The incomplete copy was rejected, the complete snapshot reopened, both conflict versions survived, trash restoration and new two-way edits succeeded, and the source and backup manifests remained unchanged. |
| Language resources | Passed for English, Russian and Armenian, 256 keys each. Three new server messages cover lock contention, quarantine capacity and retained storage. |

The final checks used the existing virtual environment. Pytest ran with temporary directories redirected to a fresh disposable location.

```powershell
python -B -m pytest -q -p no:cacheprovider --tb=short --durations=0 -r f
python -B officebridge_i18n.py --check
git diff --check
```

No confirmed data loss was observed in these tests. D1–D3 passed the automated retest within the stated scope.

## Manual results and limitations

The author and architect accepted Stage 3 with agreed limitations. All 147 automated tests passed after D1–D3 were fixed within the tested scope. The following manual observations are separate from the automated cases.

- **A6.** Native Edge uploaded and downloaded a 128 MiB file (134,217,728 bytes). The Windows agent transferred the same file. SHA-256 matched across the original, Edge download and agent copy.
- **M1.** Administrator and regular-user permissions were distinct as expected. Bidirectional synchronization, conflict handling, F5, Refresh, the recycle bin and restoration passed. Both interfaces worked in English, Russian and Armenian in the scenarios reviewed.
- **Reconnection.** The agent reconnected automatically after a server restart and successfully transferred a file afterward.
- **Teardown.** The test environment was stopped and the temporary certificate removed from the trust store. Test data was retained.

**Accepted limitations and outstanding work**

- On the final Ctrl+C stop, the port was released and no corresponding Python process was found. Normal completion of the BAT launcher could not be confirmed. The cause remains unknown. The author deferred a fix.
- Ctrl+A/C/V/X on the Russian keyboard layout remains a non-blocking agent limitation. Shift+Insert remains the paste workaround.
- Actual launch at Windows sign-in was not tested. Stage 3.1 must verify it before v0.1 can be released. Neither background retries nor the automated startup simulation covers this requirement.
- Disk exhaustion was simulated through failed writes and flushes. No physical volume was filled.
- The two-hour M2 run preceded D1–D3 corrections. The next extended run is scheduled for pilot operation.

## Artifacts and next decision

The original test code is in [shared fixtures](../tests/stage3_lab.py), [A1–A3](../tests/test_stage3.py), [A4–A5](../tests/test_stage3_recovery.py), [A6](../tests/test_stage3_limits.py), [M1 and M3](../tests/test_stage3_acceptance.py) and [M2](../tests/stage3_soak.py).

Stage 3 is accepted within the documented scope. The [manual checklist and outcome](STAGE_3_MANUAL.md) retain the procedure for the outstanding Windows sign-in check. Stage 3.1 requires separate authorization.
