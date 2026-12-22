# Server update and rollback trial

**22 December 2026 · Accepted within the tested scope.** The original unsigned candidate and rc2 both use Server 0.1.0, API generation 1 and SQLite schema 1. The [build record](STAGE_3_1_REPORT.md#server-rc2) lists distinct tags and digests. Both archives, images and release directories were preserved. No schema migration was involved.

The trial used synthetic data and excluded other writers. Four locked snapshots and two independent encrypted copies passed verification. The operator compared configuration and data manifests, database integrity and foreign keys, credentials, installation identity, TLS material, objects and audit history. Restore credentials and backup locations remain private.

The corrected manager verified both loaded image identities. A wrong configuration digest, conflicting Compose target and incorrect expected loaded manifest were rejected without stopping the service. In an isolated initialization, the observed POSIX umask was 0077. File creation checks confirmed 0600 for the lock, database, journal, TLS pair and installation marker and 0700 for storage directories.

| Transition | Result |
|---|---|
| Original to rc2 | Passed |
| rc2 to original | Passed with explicit target selection in the test harness |
| Original to rc2 again | Passed |

Each transition preserved authentication, TLS, the API contract, quota, file limit, settings, the recycle bin and prior audit entries. The active file matched by SHA-256 after download. The trashed object matched its stored hash. Only expected test events appeared. No unrelated data changes or service disruption were observed.

**Open limitation.** Native selection of a previous build still needs work. The trial supplied the original release directory, tag and absent build label to the corrected manager in memory. Running the rc2 rollback command alone does not select the original build. This test does not certify unattended rollback, migration reversal or a different application version. No change to that mechanism was made.
