# OfficeBridge v0.1. Stage 1.1 server stabilization

Project author — Vagan Sarukhanov

Verification date — 17.12.2026

**Status.** Stage 1.1 was approved. Migration of the live database was completed on 17.12.2026. The server was left stopped for the author's manual check.

**During preliminary testing**, the live database remained unchanged. After the author gave separate permission, the live installation moved to the new storage design. The results are recorded at the end of this report.

## Results

| Task | Implementation and verification |
|---|---|
| Separate storage | SQLite retains metadata, SHA-256, size and a random object key. The content column was removed. File bytes reside in the `objects` directory beside the database |
| Migration | Tested on an isolated copy of the existing database. A separate backup is created automatically before conversion. Checksums and preservation of records were verified |
| Streaming | The server writes incoming request chunks to disk and serves files in blocks. The web interface hashes chunks and delegates downloads to the browser's native download mechanism |
| Disconnection | A real TCP reset during an HTTPS upload and a separately simulated Windows socket shutdown failure were tested. The application's global exception handlers were left unchanged |
| Ctrl+C | A separate Windows console confirmed event handling, the “OfficeBridge server stopped” message, exit code 0 and successful rebinding to the port |
| Regression | 33 pytest checks passed, including all 22 earlier scenarios. No new dependencies |

## Storage and transfers

The object directory is created with access mode 0700. On the tested Windows system with Python 3.12.10, the new directory had protected access rules without inheriting project permissions. Existing directory permissions are not automatically overridden. The parent data directory and backups must also be protected against unauthorized access. The application does not provide disk encryption.

The server generates an opaque key of 32 hexadecimal characters. Original names and the folder hierarchy remain in the database. Storage files are not served directly. The server still authorizes each operation, separates roles, rejects stale changes and validates Windows names. When opening an object, it rejects invalid keys, links, files with multiple hard links and reparse points. The object directory must not be a symbolic link or junction.

**Upload.** The server still accepts one upload at a time. Before reading, it checks authorization, revision, file size and remaining quota including the recycle bin. The stream goes to a temporary file ending in `.part`. As bytes arrive, the server checks length and computes SHA-256. Before committing, it checks permissions, revision and quota again. Verified content is flushed to disk and renamed before its reference is committed in SQLite. An exception rolls back the transaction. The old file is removed after the new reference is committed.

A disconnection, incorrect hash or write failure cannot publish an incomplete file in the catalog. The temporary file is removed when the operation exits. At startup after an abnormal termination, leftover temporary files matching the internal naming pattern are cleaned up. Use one server instance per data directory.

**Download.** Before sending headers, the server verifies the size and hash of the open file, then rechecks permissions and whether the reference is current. The same open handle supplies 256 KiB blocks. Verification requires a second disk read but detects corruption before delivery starts. When replacement and download overlap, Windows may keep the previous object open. The server retries deletion when the handle closes.

**Browser and API.** Existing routes, upload parameters, the X-SHA256 header, roles, token, state structure and revisions were retained. Downloads at `/api/file/{id}` continue to work. The browser also sends an optional `sha` parameter to check expected content. A mismatch returns HTTP 409. The appearance of the interface was preserved.

Before uploading, the browser computes SHA-256 in 1 MiB chunks. Results were compared with Web Crypto at ten input lengths, including block boundaries and 1 MiB. On download, the browser saves the attachment directly. The server verifies the hash before delivery. The browser does not reread the saved file from the user's disk. For independent verification of the saved copy, compare it with the original using Get-FileHash.

Default limits remained 32 MiB per file, 512 MiB in total and 90 seconds per upload. A replacement needs space for the new version until the write completes. The quota counts payload data. Allow separate disk capacity for SQLite, backups and maintenance operations. Full version history and resuming partial transfers were not added.

## Migration and verification of source data

1. Before changing storage, the project contents, Git state and tests were reviewed. No server was listening on the default local port. The source database had no SQLite sidecar files. A separate byte-for-byte copy was obtained and its checksum verified.
2. The first conversion ran only in an isolated test directory. This directory was excluded from Git and protected with separate access permissions. The copy contains project data and must not be published. User names, document names, secrets and checksum values are omitted from this report.
3. The migration tool checks for the legacy schema and confirms that neither SQLite sidecar files nor a pre-existing object directory are present. Before conversion, it creates `backup-stage1-…/officebridge.db` and verifies its SHA-256. All structural changes operate on a temporary copy on the same disk.
4. SQLite blobopen reads contents in 256 KiB chunks. The original size and SHA-256 of every file are checked. The data is verified again from disk. After dropping the content column, the tool runs VACUUM, the SQLite integrity check and the foreign key check.
5. The tool rechecks the source and backup before switching. It moves the prepared object directory into place, then replaces the old database with the prepared database using os.replace. If that operation returns an ordinary error, the directory is moved back into the temporary area. The source database stays in place.
6. On the copy, all user, session, agent settings, log and SQLite sequence records and all previous tree fields were compared, including identifiers, parents, recycle bin status and modification times. No differences were found. The original copy's recycle bin was empty. Migration of a deleted file, restoration and transfer of an empty file were verified with a synthetic database.
7. A further temporary copy was used for an authenticated state request and download through an ASGI client without opening a network port. The received content hash matched the source. These requests did not affect the live log.

### Transition after separate authorization

Use the following command from the project root for a **fresh test copy** with the original schema.

```powershell
.\.venv\Scripts\python.exe -B -m server.migrate .\private\test-copy
```

The command expects a directory containing `officebridge.db`. It changes the specified copy. It rejects a second run on an already converted database. The `test-copy` folder name is an example.

For the live transition after the author's approval, stop the server, prevent concurrent database access and allow space for the backup, temporary database, extracted objects, journals and VACUUM. Separately preserve the original data directory, configuration and a compatible Stage 1 server version. If the migration tool warns about WAL, SHM or journal files, do not delete them manually. Verify that SQLite has shut down and the copy is consistent.

Then run the migration tool against the agreed directory, verify the backup, start the BAT launcher and check sign-in, the tree, downloads, SHA-256, the recycle bin and the log before allowing users to resume changes. After migration, back up the database and object directory together while the server is stopped. The key, certificate and configuration also require protected backups.

**Rollback.** Stop the server and separately preserve the entire current directory. Restore the original database from the verified backup into a separate directory with its settings and certificate. Use a compatible Stage 1 server. Verify sign-in and contents. Do not mix the pre-migration database with the new object directory. If users have added data since migration, preserve and reconcile it separately first. Failure scenarios were tested both before the switch and during database replacement. A full rollback of the live server was not performed.

The database and directory switches are separate filesystem operations. Power loss between them may leave the old database beside the prepared object directory. In that case the tool stops on a repeat migration attempt. Compare the data against the backup. Similarly, a crash between publishing content and committing its reference may leave an unreferenced object. Only unfinished internal temporary files are removed automatically. Deleting arbitrary content without checking references is unsafe.

## Windows diagnostics and shutdown

In the installed Python 3.12.10, `_ProactorBasePipeTransport._call_connection_lost` calls `socket.shutdown(SHUT_RDWR)` after notifying the protocol. If Windows reports a reset connection at this point, error 10054 reaches the asyncio callback handler while the transport is already closing. This can occur when a client abruptly closes a connection. The available information did not identify which client or action caused the original messages reported by the author.

A series of 50 forced local TCP disconnections did not reproduce the original traceback. To isolate the mechanism, a test socket returned WinError 10054 from shutdown. Proactor reproduced the exception message in the specified callback. The same test passed without error with Selector.

On Windows, Uvicorn now runs with `asyncio.SelectorEventLoop` within the server process. Other platforms retain the default loop selection. The system asyncio policy, standard library and global exception handler were left unchanged. This choice suits the local small-office application. On Windows this event loop has limitations on socket counts and subprocess support. High concurrency was not tested.

At the HTTP layer the application handles the specific ClientDisconnect event. During an actual TCP reset using SO_LINGER partway through an HTTPS request, the temporary file disappeared, revision and storage usage remained unchanged, and the retry succeeded. Code 499 represents a disconnection at application level. A disconnected client may never receive the response.

The console displays an explicit stop message when Uvicorn returns. The automated test created a separate hidden Windows console, sent CTRL_C_EVENT to the running Python server and checked termination without a traceback and release of the port. The earlier BAT launch and sign-in test ran separately. A possible additional command interpreter prompt to terminate the batch job was not tested manually.

## Testing

These commands ran from the project root in the prepared Windows environment.

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider --tb=short -x
.\.venv\Scripts\python.exe -m pip check
node --check web/app.js
node --check web/sha256.js
git diff --check -- README.md
```

The final run reported **33 passed in 18.62s**. Dependencies were consistent. Both JavaScript files passed syntax checks. Git warned that LF would be converted to CRLF in the README and reported no whitespace errors.

| Checks | Count |
|---|---:|
| Previous API, Edge interface, first startup and BAT scenarios | 22 |
| Migration, recycle bin, incorrect hash, switch failure, object protection and temporary file cleanup | 5 |
| 8 MiB stream, disk corruption, TCP reset, replacement during an open read, recycle bin purge and write failure | 4 |
| Ctrl+C and the WinError 10054 model | 2 |

The streaming test confirmed receipt of multiple request chunks and a matching hash for the blocks served. Exact peak process memory and maximum load were not measured. Edge testing covered the interface, upload, download and byte-for-byte equality of the test file. Browser test requests passed through HTTPX trusting only the test certificate. TLS verification remained enabled.

## Changed files

- `server/objects.py` and `server/migrate.py` — file objects and offline migration.
- `server/store.py`, `server/app.py` and `server/__main__.py` — storage schema, streaming API, Windows startup and the shutdown message.
- `web/app.js`, `web/sha256.js` and `web/index.html` — chunked hashing, script inclusion and native browser downloads.
- `tests/conftest.py`, `tests/test_web.py`, `tests/test_storage.py`, `tests/test_transfers.py` and `tests/test_shutdown.py` — test environment and automated checks.
- `README.md` and `docs/STAGE_1_1_REPORT.md` — upgrade procedure and report.

The agreed specification was unchanged during the stage. There was no Windows agent development, dependency installation, VPS access, commit or push during this work. Test servers were stopped.

## Live migration on 17.12.2026

After separate authorization from the author, the database at `data\officebridge.db` was migrated. The new contents were placed in `data\objects`. No source code changed during the live migration.

### Preparation and rollback

Checks covered OfficeBridge processes, absence of a listener on the configured port, exclusive access to the database and absence of active SQLite journals. Free disk capacity was sufficient for copying and converting the database. Checks were repeated before switching.

The backups were retained. The public report uses path templates relative to the project root.

| Path | Contents and verification |
|---|---|
| `backups\stage1-<date-time>\data` | Complete original data directory, including the certificate and private key. The file set and SHA-256 of each file were verified before migration |
| `backups\stage1-<date-time>\restore-check` | Trial restoration from the full backup. SQLite integrity, foreign keys, file contents and the certificate and key pair were checked |
| `backups\stage1-<date-time>\stage1-runtime.zip` | Stage 1 rollback package. Server modules and app.js came from the snapshot taken before Stage 1.1. The new hashing script was removed from the HTML. The previous styles, BAT file and dependency list were included. ZIP integrity was verified |
| `data\backup-stage1-<identifier>\officebridge.db` | Second backup of the original database created by the migration tool. SHA-256 matched the database in the complete backup |

The backup directory's owner, disabled permission inheritance and access limited to the owner, SYSTEM and administrators were verified. The backups contain confidential data. Never publish them or add them to Git.

For the rollback check, the previous storage module was imported from the ZIP and run against the trial restoration. It opened the old schema, found the administrator, calculated storage usage correctly and read every BLOB while verifying SHA-256. Neither server nor browser was launched during the rollback check. To revert if necessary, use a separate folder, extract the Stage 1 package, restore the original `data` directory from the complete backup and prepare a compatible .venv. Before switching back, preserve the current data and `objects` separately and account for changes since migration.

### Execution and final comparison

The standard `server.migrate.migrate` function was called from the local Python environment for the `data` directory. An independent read-only check followed.

- SQLite returned `ok` for `PRAGMA integrity_check`. `PRAGMA foreign_key_check` found no violations. The BLOB column `content` was absent.
- Record counts and contents matched the original for users, sessions, agent settings, logs and SQLite sequences. Tree metadata was compared in both directions, including parents, names, modification times and deletion markers.
- All directories and files were preserved. The recycle bin started and remained empty. File size and SHA-256 were confirmed. The on-disk object list exactly matched the database references. No temporary files remained.
- The certificate and private key files retained their original SHA-256 values. The pair loaded successfully into a local TLS context without a network connection.

The live server was not started during migration. The author could open `start_server.bat` and sign in with the existing account for manual verification. No repeat migration was required.
