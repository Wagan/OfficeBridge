# OfficeBridge v0.1. Stage 1 report

Project author — Vagan Sarukhanov

Verification date — 16.12.2026

Stage 1 was assessed against specification revision 1.1 and the [development plan](DEVELOPMENT_PLAN.md). The [current specification](SPECIFICATION.md) is revision 1.2.

**Result at the time of this report.** The server and Russian-language web interface were ready for local acceptance testing on Windows. Open `start_server.bat` to start the server in this workspace. The automated checks passed. Acceptance by the author was still pending.

**Subsequent history.** The author accepted Stage 1. This report retains the original BLOB storage design and Stage 1 test results. See [Stage 1.1](STAGE_1_1_REPORT.md) for the later migration and streaming implementation. Interface labels below are translated from the Russian build.

## Implemented functionality

- One shared folder for all authenticated users, nested and empty directories, creation of empty files, upload, download, explicit replacement, renaming and moving items to the recycle bin.
- Restore items under their original names or new names. Restoring a deleted folder restores its contents. If its parent is also in the recycle bin, restore the parent first. Files deleted separately beforehand remain in the recycle bin. Only an administrator can permanently delete an item from the recycle bin, after typing its name. If a parent is permanently deleted, descendants deleted separately can be restored at the root.
- Sign-in with a login and password, sign-out, and administrator and user roles. Administrators can add, block and unblock users and view the most recent 100 of the 2,000 retained log entries. Blocking a user terminates active sessions. Passwords are hashed with scrypt and an individual salt. A session lasts up to 8 hours. After 10 failed attempts within a minute, sign-in is temporarily restricted across the local server.
- Register one agent by issuing an individual token. A new token replaces the old one. Revocation terminates access. The interface displays the time of the agent's most recent message. No Windows agent connection was expected until Stage 2.
- Mandatory HTTPS, permission checks, a secure cookie, origin validation and a special header for requests that change data. The database and key are not publicly accessible. Passwords and tokens are excluded from the log. Only hashes of authentication secrets are stored in the database.
- Stage 1 stores files as SQLite BLOBs. User-supplied names never become server filesystem paths. Checks cover name components, Windows reserved names, separators, case collisions and the type of the parent object. The web resource handler cannot serve the database or operational data.
- The server verifies size and SHA-256 before writing an upload. Both the server and browser verify downloaded data. Catalog changes, file writes, revision increments and audit records share one transaction. An interrupted upload is never published.
- The server checks the revision number on tree changes. If another client has already changed data, the server rejects the stale write. The user's original local file remains intact. Refresh the list, select the file again using Upload file and supply another name if prompted. Explicit replacement after confirmation does not retain the old version. Automated comparison of both copies belongs to Stage 2.

## Structure and dependencies

| Path | Purpose |
|---|---|
| `start_server.bat` | Start from the project root using the prepared .venv |
| `server/__init__.py`, `server/__main__.py` | Package, first administrator, local certificate, settings and Uvicorn startup |
| `server/app.py` | FastAPI, sessions, roles, file operations, agent status and token |
| `server/store.py` | SQLite schema, transactions, passwords, name validation, recycle bin and log |
| `web/index.html`, `web/style.css`, `web/app.js` | Russian interface using HTML, CSS and JavaScript with no build step or external resources |
| `requirements.txt` | FastAPI for REST, Uvicorn for HTTPS and cryptography for local certificate generation |
| `requirements-test.txt` | pytest for testing, HTTPX for verified HTTPS requests and Playwright for driving the installed Edge browser |
| `tests/conftest.py`, `tests/test_server.py` | Isolated test server and API checks |
| `tests/test_launcher.py`, `tests/test_web.py` | Initialization, BAT launcher and browser scenario |
| `README.md`, `docs/STAGE_1_REPORT.md` | Startup, tests, results and acceptance |

The SQLite tables are `users`, `sessions`, `settings`, `entries` and `events`. The settings record contains the current revision, token hash and time of the last agent message. The catalog stores the parent, name, type, bytes, SHA-256 and deletion group. The recycle bin catalog resides in the same database.

## Starting on Windows

1. The virtual environment and dependencies were prepared in this workspace. For a fresh project copy, follow the [README](../README.md#local-startup). Tested with Python 3.12.10.
2. Double-click `start_server.bat`. At first startup, choose a login of up to 48 characters using letters, digits, periods, hyphens or underscores. Enter and confirm a password of 12–128 characters. Input is hidden. Keep the password in a safe place. Password reset is not yet available.
3. Keep the window open. Wait for the local certificate checksum and server address. The server binds to the IPv4 loopback address. Other computers cannot connect to this instance.
4. After configuring trust, open [https://localhost:8443](https://localhost:8443). You may also use [https://127.0.0.1:8443](https://127.0.0.1:8443). Use the same address throughout the test.
5. Press Ctrl+C in the server window to stop it. If the command interpreter asks whether to terminate the batch job, confirm. Restarting retains data and the certificate.

<a id="https"></a>
### Trusting the local certificate

The server generates a self-signed certificate valid for 365 days for localhost and 127.0.0.1 only. Until trust is configured, the browser may refuse the connection. Do not disable TLS verification or enter a password on a page displaying a certificate warning.

If computer policy permits trusting a local certificate, run the following check in a separate PowerShell window from the project directory. The command assumes the default data location.

```powershell
Get-FileHash -Algorithm SHA256 .\data\localhost.crt
```

Compare every digit and letter of the file hash against the File SHA-256 line in the running server's window. Letter case does not matter. Stop if the hashes differ. If they match and you agree to add trust, open that exact `localhost.crt` and choose Install Certificate → Current User → Place all certificates in the following store → Trusted Root Certification Authorities. Do not import the private key or install the certificate for the entire computer. Restart Edge and check that warnings are gone. If policy prevents installation, contact the computer administrator.

Trust persists after the server stops. To remove it, open `certmgr.msc` for the current user, locate the added certificate in the same store and compare its thumbprint in Properties with that of the opened `localhost.crt` file. Remove only the matching entry. The certificate thumbprint in Properties and the SHA-256 of the file are distinct values. The application did not automatically modify system trust. Manual import into the user's profile was not tested.

### Settings and limitations

| Environment variable | Default | Purpose |
|---|---|---|
| `OFFICEBRIDGE_DATA` | `data` in the project root | Directory for the database, certificate and private key. Use a full path for a different location |
| `OFFICEBRIDGE_PORT` | 8443 | Local HTTPS port |
| `OFFICEBRIDGE_QUOTA_MB` | 512 MiB | Total limit for file contents, including the recycle bin and incoming upload |
| `OFFICEBRIDGE_FILE_MB` | 32 MiB | Maximum individual file size, configurable from 1 to 128 MiB |

These are initial values for local testing. Set the variables before launching the BAT file. Operational files at this stage were `officebridge.db`, `localhost.crt` and `localhost.key`. Restrict directory access to your Windows account. Git already ignores `data/`. Keep data out of `web/` and never publish the database or key. The application does not encrypt the database. Test with synthetic documents.

The Stage 1 server uses one process and permits one concurrent upload. It processes entire files in memory. Replacement requires enough free space for the new copy until the write completes. The quota counts content. SQLite internal pages and the transaction journal require additional disk space. Releasing quota does not guarantee a smaller database file. The shared revision may block a write even after a change in a different folder. Click Refresh and check current state before retrying. Page data refreshes on request.

## Manual browser acceptance

Use synthetic files. To test two users simultaneously, open a regular Edge window and a separate InPrivate window.

| Step | Actions | Expected result |
|---|---|---|
| 1 | Sign in as administrator. Open Settings, create a user with a separate password and sign in as that user in InPrivate | The user can access shared files and the recycle bin. Access management and the administrative log are hidden |
| 2 | Create a folder and subfolder, enter the subfolder and create an empty file. Upload a small document, download it and compare it with the original using `Get-FileHash` | The tree and empty file are visible. The uploaded and downloaded files have matching SHA-256 values |
| 3 | Rename a file. Try creating a folder named `NUL` or `..` | The rename persists and the forbidden name is rejected |
| 4 | Open the same folder in both windows and refresh both lists. Replace a file in the first. Try replacing it in the second without refreshing | The second replacement is rejected. After refreshing, upload the other version under another name and download both |
| 5 | Move a folder to the recycle bin, create another folder with the same name and restore the original | The occupied name is not overwritten. Restoring under another name recovers all contents |
| 6 | In Settings, issue and revoke a token. Block the user and refresh the second window | Registration status changes and the old user session no longer works. The token is displayed when issued and never logged |
| 7 | Open the log. Stop and restart the server. Sign in again if required | Actions and actors are visible. Files and users persist |
| 8 | In a separate test data directory, set a small quota such as 1 MiB and try uploading a larger file | The server rejects the excess. Moving files to the recycle bin does not release space against the quota |

## Automated checks

The commands ran from the project root on Windows in the local `.venv`.

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q --tb=short -x -p no:cacheprovider
.\.venv\Scripts\python.exe -m pip check
node --check web/app.js
```

**pytest result — 22 passed in 13.30 seconds, with no failures or skips.** The dependency check found no problems. JavaScript syntax validation passed. Running the server does not require Node.js.

- **19 API checks**, including 12 unsafe name variants. Tests covered rejection of an untrusted certificate, sign-in and sign-out, role restrictions, blocking, token issuance, rotation and revocation, transfers with a test client, revision conflicts, SHA-256 verification, file size and quota limits, nested deletions and restoration.
- **2 startup checks.** The first simulated login and password input and checked the password retry on mismatch, hash storage, database reopening and certificate reuse. The second started the real BAT file with a prepared temporary database on a separate port, checked HTTPS and sign-in, and stopped the test process.
- **1 scenario in the installed Edge browser** without a visible window. It covered sign-in, folder creation, upload, download with byte-for-byte comparison, moving to the recycle bin, restoration under a new name and sign-out. Playwright forwarded requests through HTTPX with test certificate verification. This did not test trust in a regular Edge profile.

The first isolated pytest run could not access the system temporary directory. The tests passed after permission for local execution was granted. The first run showed a pytest cache write warning. The final run disabled the cache. TLS verification remained enabled.

## Stage boundaries

No Windows agent was developed in Stage 1. A test HTTP client simulated its requests. Automatic comparison every 10 seconds, handling an unavailable local folder and offline conflicts, comprehensive recovery testing, testing across separate networks and deployment were deferred to subsequent approved stages. Load performance, production backups and remote printing were not tested.

The agreed specification was not edited during this stage. No VPS connections, commits or pushes occurred during implementation. The server was not left running. The next stage awaited the author's confirmation.
