# OfficeBridge v0.1 — Stage 3 manual acceptance

**Stage 3 accepted with agreed limitations.** See the [plan](STAGE_3_PLAN.md) and [full results](STAGE_3_REPORT.md#manual-results-and-limitations).

## Acceptance record

The author and architect accepted Stage 3 with agreed limitations. All 147 automated tests passed after D1–D3 were fixed within the tested scope. The following manual observations are separate from the automated cases.

- **A6.** Native Edge uploaded and downloaded a 128 MiB file (134,217,728 bytes). The Windows agent transferred the same file. SHA-256 matched across the original, Edge download and agent copy.
- **M1.** Administrator and regular-user permissions were distinct as expected. Bidirectional synchronization, conflict handling, F5, Refresh, the recycle bin and restoration passed. Both interfaces worked in English, Russian and Armenian in the scenarios reviewed.
- **Reconnection.** The agent reconnected automatically after a server restart and successfully transferred a file afterward.
- **Teardown.** The test environment was stopped and the temporary certificate removed from the trust store. Test data was retained.

The final Ctrl+C stop released the port and left no matching Python process. Normal BAT completion was unconfirmed. The cause is unknown and the author deferred a fix. Russian-layout Ctrl+A/C/V/X remains non-blocking. Disk exhaustion was simulated only. The two-hour M2 run preceded D1–D3 corrections. Repeat extended testing during pilot operation.

**Mandatory before v0.1 release.** Real Windows sign-in startup is deferred to Stage 3.1. Sections 1–2 preserve the procedure for an authorized isolated environment. The successful server restart check does not demonstrate Windows sign-in startup.

For any authorized repeat, use fresh test data and record the actual build, Windows and browser versions, outcome and elapsed time. Mark unattempted steps as pending.

## 1. Prepare an isolated sign-in test

1. Use a disposable Windows VM or an existing dedicated test account with an empty OfficeBridge profile. Confirm the account, local paths and sign-out window with the operator. Keep personal sessions, production data and previous test installations out of this exercise. Do not create an account or change Windows policies for this procedure. If no approved environment is available, postpone sign-in testing.
2. Use a prepared checkout with its working virtual environment, Python with Tk and Edge. Confirm that no OfficeBridge instance is running, that TCP port 18443 is free and that there is no existing `OfficeBridgeAgent` Run entry for this account. Stop on any collision. Never overwrite another installation's entry.
3. In a **fresh** PowerShell session in the project root, check that `$env:LOCALAPPDATA` identifies this account's normal local application directory. Use a new folder for the test. The following example refuses an existing profile or test directory. Run it **only once**.

   ```powershell
   $trial = Join-Path $env:LOCALAPPDATA 'OfficeBridge-Stage3'
   $profilePath = Join-Path $env:LOCALAPPDATA 'OfficeBridge'
   if ((Test-Path -LiteralPath $trial) -or (Test-Path -LiteralPath $profilePath)) { throw 'Use a fresh test profile' }
   New-Item -ItemType Directory -Path $trial -ErrorAction Stop
   New-Item -ItemType Directory -Path (Join-Path $trial 'share') -ErrorAction Stop
   ```
4. Use this server command block for the first launch and after each sign-in, from the project root. Confirm the test directory exists first. Keep the console open while serving.

   ```powershell
   $trial = Join-Path $env:LOCALAPPDATA 'OfficeBridge-Stage3'
   if (!(Test-Path -LiteralPath (Join-Path $trial 'share'))) { throw 'Missing test share' }
   $env:OFFICEBRIDGE_DATA = Join-Path $trial 'server'
   $env:OFFICEBRIDGE_PORT = '18443'
   .\start_server.bat
   ```
5. On first launch, create a synthetic administrator. In another fresh PowerShell window compare the SHA-256 printed by the server with `Get-FileHash -Algorithm SHA256 "$env:LOCALAPPDATA\OfficeBridge-Stage3\server\localhost.crt"`. Stop on mismatch. Use a test environment with approved trust for this test certificate. If Edge does not trust it, stop and request a separate trust decision. Do not bypass warnings or install a certificate on the working PC.
6. In a dedicated Edge test profile, open [the test server](https://localhost:18443). Create a regular test user and issue a new test token. Keep it out of the system clipboard, screenshots and reports. In a second terminal in the project root run `.\start_agent.bat` **only in this disposable account**. Set the address to `https://localhost:18443`, the folder to the trial's `share` and the certificate to its verified `server\localhost.crt`. Enter the token manually, save and start. Keep startup disabled initially. Verify a successful comparison and a new test file in both views.

The normal agent launcher is intentional here. The test BAT launcher's temporary profile override does not survive Windows sign-out. The Windows Run key and DPAPI belong to the signed-in user. Do not use this procedure under a working account.

## 2. M1 — Actual Windows startup and offline recovery (Stage 3.1)

1. With approval for the test account's startup setting, pause the agent, enable startup at sign-in and save. Check the expected server, folder and certificate again. Close the agent and stop the trial server with Ctrl+C. Sign out of the **test account** and sign back in. Leave the server stopped.
2. Without starting the agent manually, observe the desktop and Task Manager. Record the delay until one working agent window appears. Count application instances, allowing for a virtual environment launcher process. Expect one offline entry with automatic retries, no token prompt and no inbound agent listener. Confirm no second instance takes the profile lock.
3. Create a synthetic file in the test share. Restart the server using step 1.4. Expect automatic recovery, a successful comparison, a recovery log entry and exactly one copy in the browser after Refresh. Record elapsed time and the next two stable cycles. Confirm the normal profile, language and interval persisted.
4. Pause, disable startup and save. Close both applications, sign out and back in again. Confirm the test Run entry is absent and no agent launches during two minutes of observation. Start the server and agent manually for the next checks. Leave startup disabled.

## 3. M1 — Native browser and agent together

1. Use independent administrator and regular-user sessions without Playwright or request interception. In English, exchange a small file in a nested folder. Check the regular user can exchange files and cannot administer accounts or tokens. Compare the source and saved download outside the share with `Get-FileHash -Algorithm SHA256`.
2. Switch to Russian. Pause after a confirmed cycle, make different edits locally and through the browser, then resume. Wait for successful synchronization. Verify exactly two expected contents and hashes in both views. Refresh in the same folder, then use F5 and reopen the nested folder. Record any discrepancy with the revision and cycle time. The known Russian keyboard shortcut limitation is non-blocking. No clipboard exercise is required.
3. Switch to Armenian. Move one test file to trash, restore it, then verify its name and hash. Compare localized operation records, connected status, last success and the earlier recovery entry. Confirm that switching languages alone did not change names, revisions or content. This check covers the selected workflow only.
4. Review the automated M2 measurements and M3 restore evidence in the report. Record acceptance or deviations. Do not repeat the endurance run or inject faults manually unless an unresolved result warrants a separate authorized investigation.

## 4. A6 — Native Edge save at the configured maximum

1. The intercepted Edge test verified uploads at 128 MiB. The separate native browser check succeeded at that size. It was required because Playwright also lost its target in a server-free control. Use native Edge with no request interception. Stop the test agent and server. In a separate PowerShell session set `$env:OFFICEBRIDGE_FILE_MB = '128'`, then run the server block in step 1.4 in that session. Confirm the trial URL, 128 MiB file limit, sufficient quota and free space. Do not use any other server.
2. In another PowerShell window generate a new disposable file outside the share. Keep the two paths distinct.

   ```powershell
   $trial = Join-Path $env:LOCALAPPDATA 'OfficeBridge-Stage3'
   $sample = Join-Path $trial 'sample-128.bin'
   $saved = Join-Path $trial 'saved-128.bin'
   if (Test-Path -LiteralPath $saved) { throw 'Use an unused destination' }
   $stream = [IO.File]::Open($sample, [IO.FileMode]::CreateNew)
   try { $stream.SetLength(128MB) } finally { $stream.Dispose() }
   Get-FileHash -Algorithm SHA256 $sample
   ```
3. Upload the generated file as a new item, download it through the normal browser button and choose the unused `saved-128.bin` path. Confirm exactly 134,217,728 bytes and matching SHA-256 using `(Get-Item -LiteralPath $saved).Length` and `Get-FileHash -Algorithm SHA256 $saved`. Record whether the save completed and any sanitized browser error.
4. Restart the test agent and verify transfer of the same file. Compare the size and SHA-256 of all three copies before teardown.
5. Verify startup remains off. Close test applications, stop only the trial server and close the dedicated PowerShell sessions to discard the environment overrides. Keep all test material protected. Do not publish profiles, secrets, certificates, personal paths or raw network captures. Report pending checks and defects to the author and wait for a decision before any further stage.
