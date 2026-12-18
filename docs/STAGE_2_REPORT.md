# OfficeBridge v0.1. Stage 2 — Windows agent

Project author — Vagan Sarukhanov

Initial verification — 17.12.2026. Manual trials and final adjustments — 18.12.2026.

**Status at the final review.** All six follow-up tasks from manual acceptance were completed and rechecked. At that point Stage 2 awaited the author's confirmation.

**Subsequent decision.** The architect and author accepted Stage 2, the manual acceptance results, final adjustments and regression tests. The agreed English authorship standard was also accepted. The Stage 2 checkpoint on GitHub is `f125101778d2d4eff19e925d57cae573e20481b7`. The following report preserves the sequence of checks leading to that decision. Interface labels and messages are translated from the Russian build.

## Follow-up tasks after manual acceptance

| No. | Task | Confirmed result |
|---|---|---|
| 1 | Investigate caching | The checked responses contained `Cache-Control: no-store`. Stale cache was not confirmed as the cause. Interruption of the initial state request was reproduced. After the fix, the open tab retries the read after 3 seconds and recovers without a forced reload |
| 2 | Correct the token prompt | If settings exist without a stored secret, the agent prompts for a token. The incorrect confirmation is gone |
| 3 | Clarify the local folder error | When the folder disappears, the agent reports “Local folder unavailable” and suggests checking the path, disk connection and permissions. Deletions do not propagate |
| 4 | Eliminate duplicate errors | Two identical consecutive failures produced one log entry. The agent automatically made another attempt |
| 5 | Log recovery | A successful comparison produced one entry reading “Connection restored. Synchronization resumed successfully.” |
| 6 | Check both conflicting versions | Exactly two versions remained after another comparison. The bytes and SHA-256 of each local and downloaded copy matched its own original and the API data |

After the authorship headers were updated, the full suite of 62 tests passed in 32.12 seconds. During status reconfirmation on the isolated installation, **all 9 targeted tests passed in 12.97 seconds**. This was a separate automated run. The author had previously completed nine groups of manual checks. No further source code changes were needed.

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider --tb=short tests/test_web.py::test_edge tests/test_agent.py::test_window_loop tests/test_agent.py::test_no_unsafe_deletion tests/test_agent.py::test_conflict_and_replay tests/test_agent.py::test_stream_retry
```

**Result.** Open `start_agent.bat` from the project root. The agent runs under a regular Windows account. When opened manually, it starts exchanging files after the user clicks Start. Automatic startup was not enabled on the working PC. The server and API were unchanged. The web interface gained recovery after a failed state request.

## Installation and startup

Tested on Windows with Python 3.12.10 and Tk 8.6.15. The prepared `.venv` already contained HTTPX 0.29.0, used for outbound HTTPS and streaming transfers. No additional software was installed on the computer. Tkinter, DPAPI, SQLite on the server and Windows registry access require no separate packages for the agent.

For a new project copy, run the following PowerShell commands from the project root. Skip the first command if `.venv` already exists.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-agent.txt
.\start_agent.bat
```

Running the server in the same environment also requires the dependencies in `requirements.txt`. The BAT file checks for the environment, Tkinter and HTTPX. It launches the window through pythonw. A second instance using the same profile is blocked.

### Settings

| Field | What to enter |
|---|---|
| HTTPS server | An address without a login, password or extra path. The default is `https://localhost:8443`. In Stage 2 the local server listens only on the loopback address |
| Agent token | An administrator issues the token under Settings in the web interface. Issuing a token replaces the previous one. After successfully saving it, leave the field blank to reuse it. Reenter it if the address or certificate path changes |
| Local folder | An existing dedicated local disk folder outside the project and agent profile. Do not select an entire user profile, system directory, server data directory, network drive or another synchronization system's tree |
| Certificate | Leave blank if the system already trusts the server. For a self-signed server, select its public PEM certificate `localhost.crt` after comparing its SHA-256 with the server output. Never supply `localhost.key` |
| Interval | From 1 to 86400 seconds. The default pause between completion of an attempt and the next comparison is 10 seconds |
| Start at sign-in | Explicit user choice. Saving a changed checkbox manages only the OfficeBridgeAgent value under the current Windows user's Run key. To disable startup, clear the checkbox and save |

Save checks local parameters and stores them. The agent verifies the server's identity and the token's validity when connecting. Start saves the settings and begins comparing immediately. The agent requests confirmation on first folder selection and when the address or folder changes. Pause safely finishes the current operation and makes the settings editable again. A network wait may delay this until the timeout. Closing the window stops the agent. The sign-in startup setting remains effective until disabled.

The window displays connection status, the last successful comparison time in the current session and up to 500 log lines. The agent retries automatically after errors. Refresh the web interface to see the last agent message time. A connection report alone does not confirm that synchronization finished.

## Data preservation

- Settings and state reside in `%LOCALAPPDATA%\OfficeBridge`. In `settings.json`, Windows DPAPI encrypts the token and binds it to the current user and server address. The plaintext token is never passed on the command line or logged. A move to another PC may require a new token.
- The agent checks the server certificate and host name. It does not use HTTP, credentials embedded in addresses or automatic redirects to transmit a secret. By default, it uses system trust. An explicitly selected file supplies trust for the agent connection.
- `state.json` records the address, root identity, folder marker, last confirmed revision, relative names, types, identifiers and SHA-256 values. The agent atomically replaces the state after verifying that the trees match. A checksum detects accidental state corruption.
- The selected folder reserves `.officebridge`. Its contents are excluded from server uploads. It contains a marker, temporary files, a local recycle bin and `base` with one confirmed copy of each unique file content. This copy is needed if a file has already been deleted on the PC and replaced through the browser. The server API no longer has the previous bytes after replacement. In that conflict, the previous version goes into the local recycle bin and the current version returns to the PC.
- Allow space for working files, up to another full tree for confirmed copies, temporary files and the recycle bin. After a successful comparison the agent removes obsolete base copies that are no longer needed. The local recycle bin is not emptied automatically. The agent does not keep complete version history.

### Exchange rules

| Situation | Behavior |
|---|---|
| First pairing, missing or corrupted state, a different root or a lost marker | Merge without propagating deletions. Keep different files with the same name separately |
| One side changed | Update the other side. Compare content by SHA-256 rather than modification time |
| Both sides edited a file differently | Keep the server version under the original name. Upload the local version under a name containing a conflict marker and part of the hash. If quota is exceeded, leave the original intact |
| A file conflicts with a directory | Give the local item a separate conflict name. Synchronize both items |
| One side deleted an item with no competing change | A local deletion moves the item to the server recycle bin. A browser deletion moves the PC copy to the local recycle bin, whose literal Stage 2 path is `.officebridge\Корзина` |
| Deletion conflicts with an edit | Preserve the edit. The deleted version remains in the server or local recycle bin according to the direction of the operation |
| Root unavailable, traversal error or state lost before deletion | Stop propagating deletions. After fixing the cause, wait for the next comparison. If the root itself was replaced, pause the agent and check the folder before restarting |
| Disconnection | Do not confirm state prematurely. The next attempt compares both sides again and retransmits an unfinished file in full when necessary |

Before upload, the existing API checks authorization and the catalog revision. Uploads and downloads use chunks of up to 256 KiB. During download, SHA-256 is checked on the temporary file. The file takes its destination only after a second version check. Before deleting, the agent checks state, root availability and the tree again. Links, junctions, multiple hard links, incompatible names and case collisions stop the operation.

The agent recognizes a rename within the same parent by identifier when the match is unambiguous. Moving between directories may require another transfer and space against the quota for the previous item in the recycle bin. The application is intended for one small-office folder. It traverses the tree sequentially, checks contents and retrieves the current server state after changes. On large trees the effective cycle may take longer than the configured pause.

<a id="manual"></a>
## Manual acceptance without the live database

Use only `start_test_server.bat` and `start_test_agent.bat` from the project root. In a prepared environment no PowerShell session is needed to launch them. For a new installation, first prepare `.venv` and install server and agent dependencies as described in the [README](../README.md).

Both launchers use the persistent `%LOCALAPPDATA%\OfficeBridge-Test` folder outside the repository. Paste the path into the File Explorer address bar to open it. Restarting does not clear data.

| Subfolder | Contents |
|---|---|
| `server` | Separate database, file storage, test certificate and key |
| `profile\OfficeBridge` | Test settings, DPAPI-protected token and comparison state |
| `share` | Dedicated exchange folder for synthetic files |

Environment changes apply only to the launched processes. The Windows account shares one startup registry setting. **Do not change the startup checkbox during testing.** Use a separate private browser window because cookies for one host may be sent to different ports. Never issue a test token on the live server.

### First launch

1. Open `start_test_server.bat` and keep the window open. Check the address `https://localhost:18443` and directory `OfficeBridge-Test\server`. If the port is occupied, stop testing and investigate. On first launch, set the test administrator login and password. The server will generate its own certificate and key pair in the test folder.
2. Follow the [browser certificate trust instructions](STAGE_1_REPORT.md#https). Use only the test file. To compare it with the hash in the test server window, run this command in PowerShell.

   ```powershell
   Get-FileHash -Algorithm SHA256 "$env:LOCALAPPDATA\OfficeBridge-Test\server\localhost.crt"
   ```

   The BAT files do not install certificates. Do not disable TLS checks or replace existing certificates. If the browser does not trust the test certificate, configure trust manually only with the appropriate permission.
3. Open the [test web interface](https://localhost:18443) in a private window. Sign in as the test administrator and issue a token in Settings.
4. Open `start_test_agent.bat`. Verify the address with port 18443, the `share` folder and the test certificate `server\localhost.crt`. On first launch the BAT file prepopulates only these fields and a 10-second interval. The agent prompts for a token. **Paste the test token manually the first time.** Click Start. Do not substitute live values for the address, certificate or folder.

### Exchange checks

5. Create a subfolder, an empty folder and a small text file in `share`. After the comparison, click Refresh in the browser. Download the file to a separate folder and compare SHA-256. Upload another file in the browser and confirm that it appears on the PC.
6. Test renaming in both directions. Delete one file on the PC and confirm that it appears in the web recycle bin. Restore it through the browser. Delete another file through the browser and check the local recycle bin.
7. Click Pause. Make different edits to the same previously synchronized file on the PC and in the browser. Click Start. After two cycles, verify that exactly two versions with different names are present.
8. Stop the test server with Ctrl+C. Modify a file on the PC. Open `start_test_server.bat` again. Verify automatic recovery without duplicates. Close the agent and reopen `start_test_agent.bat`. After successfully saving the token, leave the field empty. Click Start and check that settings were retained.
9. Temporarily rename the entire `share` folder while the agent is running. Nothing should disappear from the browser. Restore the original folder name. Revoke the test token and verify that the agent reports access denial. Issue a new test token to continue.
10. Close the test agent, stop the server with Ctrl+C and close the private browser window. If you manually added trust for the test certificate, remove only its entry after checking the thumbprint when acceptance testing is over.

### Subsequent launches

Open `start_test_server.bat` first, followed by `start_test_agent.bat`. The saved files and profile are reused. If the test certificate is missing, the agent launcher asks you to start the test server first. If the stored address, folder or certificate differs from the test values, the BAT file stops without overwriting the profile.

Both launchers were tested twice with a temporary LOCALAPPDATA value, a synthetic database and a test account. HTTPS sign-in on port 18443, opening and closing the agent window and preservation of the certificate, modified interval and test file across a restart were confirmed. The Windows trust store was left unchanged.

## Automated checks

The tests used temporary pytest folders and databases, separate loopback ports, synthetic documents and test certificates. The live database and file storage were not used.

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider --tb=short -x tests/test_agent.py
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider --tb=short -x
.\.venv\Scripts\python.exe -m pip check
```

| Check | Result |
|---|---|
| Agent alone | 29 passed in 12.74 seconds |
| Full suite | 62 passed in 33.48 seconds, including all 33 checks from Stages 1 and 1.1 |
| Dependency check | No problems found |

Coverage included nested and empty directories, zero-length files, Cyrillic names, replacements, renames, recycle bins, conflicts, insufficient quota, a lost response after saving a conflict copy, restart, token revocation, an untrusted certificate, DPAPI, single-instance locking, unsafe names and hard links. Tests also covered folder disappearance and replacement, state corruption, a lost marker, traversal failure and loss of state before deletion.

A separate test interrupted a 3 MiB HTTPS upload after the first block. The incomplete object was never published. Retransmission and downloading the file again produced the original hash. When downloaded bytes were altered, the local version and state survived.

A hidden Tkinter window with a temporary profile was used to verify saving settings, pause, resume and automatic retry after a simulated network failure. Opening and closing the window through the BAT launcher with temporary LOCALAPPDATA was also checked separately. The first attempt to find the window on a separate desktop did not locate it. The window was then located by the test process ID and closed. Adding and removing startup registration were checked using a mock registry. Actual autostart and signing back in to Windows were not tested.

## Manual acceptance and final adjustments on 18.12.2026

The author reported completing all nine functional test groups with no critical defects. The following results come from subsequent checks on an isolated installation.

### Web interface recovery

On a temporary HTTPS server, responses for the home page, two JavaScript files, the stylesheet and the state API were checked before and after restart. The responses contained `Cache-Control: no-store`. With an active session, a normal reload opened the workspace. The investigation did not confirm that stale cache made Ctrl+Shift+R necessary.

In Edge, the server was stopped after the page loaded but before the first `/api/state` response. When the request broke, the tab displayed an error. The sign-in form and file list remained hidden even after the server restarted. This explains one way the tab could become unresponsive. Available evidence could not establish whether it caused the author's original observation.

The loaded page now retries the read after three seconds when reading state fails over the network or returns HTTP 502, 503 or 504. It does not automatically retry writes. On the test installation, the workspace reopened without reloading the tab. If the server was down before delivering the HTML or scripts, open the page again after startup. The Edge test used Playwright request interception with TLS verification through HTTPX. Headers were also checked directly. Cache behavior in an ordinary user browser profile was not measured separately.

### Agent prompts and log

- A prefilled test profile without a stored secret prompts for a token. The saved-token message means the profile contains a token. The server checks its validity when connecting.
- The agent distinguishes an unavailable local folder, an untrusted certificate, failure to load a certificate file, connection refusal, timeout, a busy file, insufficient disk space and access errors.
- Consecutive identical errors are logged once. Attempts continue at the selected interval. After a successful comparison, the agent reports restored connectivity or resolution of a local error and resumption of synchronization. A new series of failures is logged again.

### Data verification and regression

The same previously synchronized file was changed concurrently on the test server and in a separate local folder. After two comparisons, exactly two versions remained. For each, the original bytes were compared with the local copy and the downloaded object. The SHA-256 values for the source, local file, downloaded response, catalog field and X-SHA256 header matched for each version. In the background loop test, two identical connection failures produced one error entry. The successful retry produced one recovery entry.

The full rerun of `.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider --tb=short -x` completed successfully. All 62 tests passed in 33.97 seconds without skips. Existing agent and Edge scenarios were extended. Both `node --check web/app.js` and `.venv\Scripts\python.exe -m pip check` passed. Live data and certificates were not used.

The final adjustments changed `agent/desktop.py`, `agent/office_sync.py`, `web/app.js`, `tests/test_agent.py`, `tests/test_web.py` and this report. The architecture, synchronization rules, server API and visual design were preserved.

## Changes in this stage

- `agent/desktop.py` — Tkinter window, background loop, status and log.
- `agent/office_sync.py` — HTTPS, name and path validation, scanning, transfers, recycle bin, conflict handling and state.
- `agent/windows.py` — DPAPI, startup registration and single-instance locking.
- `start_agent.bat`, `requirements-agent.txt` — local startup and dependency.
- `start_test_server.bat`, `start_test_agent.bat` — persistent isolated launchers for manual acceptance.
- `tests/test_agent.py` — automated agent checks.
- `README.md`, `.gitignore`, `docs/STAGE_2_REPORT.md` — startup procedure, service directory exclusion and report.

At the close of this work, Stage 3, cross-network testing, deployment and printing had not been undertaken. No commit or push was made during the implementation step. Further work awaited acceptance by the author. The subsequently authorized Stage 2 commit and push are recorded in the status update above.
