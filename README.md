# OfficeBridge

[English](README.md) · [Русский](README.ru.md) · [Հայերեն](README.hy.md)

[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)

OfficeBridge is a lightweight, self-hosted gateway for secure file exchange and remote printing between independent computer networks. Client computers do not need public IP addresses.

OfficeBridge is an international open-source project of Magnetoring LLC (Armenia).

**Available now for local testing**

One Windows agent and multiple browser users can securely exchange files in both directions. The current build supports English, Russian and Armenian interfaces, nested folders, conflict handling and recycle bin recovery.

**Release status**

Server and Windows Agent 0.2.0 RC1 passed [pilot acceptance](docs/STAGE_0_2_PRINTING_PLAN.md#15-pilot-acceptance) for remote PDF printing through the Web interface.

Server 0.2.1 RC1 and Agent 0.2.0 RC1 passed the [single-user IPPS pilot](docs/STAGE_0_2_PRINTING_PLAN.md#21-physical-ipps-pilot-acceptance) with physical output from Word and Excel. Windows cross-profile credential isolation remains unverified.

Signed pre-releases · [Server 0.2.1 RC1](https://github.com/Wagan/OfficeBridge/releases/tag/server-v0.2.1-rc1) · [Agent 0.2.0 RC1](https://github.com/Wagan/OfficeBridge/releases/tag/agent-v0.2.0-rc1) · [Upgrade procedure](docs/STAGE_0_2_PRINTING_PLAN.md#upgrade-from-server-020-rc1)

## Author

- Author: Vagan Sarukhanov
- Company: Magnetoring LLC (Armenia)
- Email: vagan@magnetoring.am

## Architecture

- **Server** — Python, FastAPI, SQLite and HTTPS, designed for deployment on a VPS.
- **Agent** — a Windows application that synchronizes a selected folder and will process print jobs in later releases.
- **Web** — a browser interface that requires no additional software on the remote PC.

The agent initiates outbound HTTPS connections. There is no need to join local networks or open inbound ports on client PCs.

## Roadmap

Stages 1, 1.1, 2, 2.1 and 3 have been accepted. Stage 3.1 is in progress.

| Version | Stage | Scope |
|---|---|---|
| v0.1 | 1, 1.1 and 2 | Server, web interface, server stabilization, Windows agent and bidirectional file exchange |
| v0.1 | 2.1 | English, Russian and Armenian interfaces and community translations |
| v0.1 | 3 | Comprehensive local testing |
| v0.1 | 3.1 | Packaging, installation, updates and rollback |
| v0.1 | 4 | VPS deployment and practical trials |
| v0.2 | 5 | Remote PDF printing from a browser through the existing server and Windows agent |
| v0.2.1 | 5.1 | Native IPPS · single-user pilot accepted |
| v0.3 | 6 | Extensions based on pilot feedback |
| v1.0 | 7 | Stable release |

See the [technical specification, revision 1.3](docs/SPECIFICATION.md) and [development plan](docs/DEVELOPMENT_PLAN.md) for full requirements and acceptance criteria.

## Current status

**Pilot** · Server 0.2.0 RC1 / Windows Agent 0.2.0 RC1 · [WebDAV](docs/STAGE_0_1_3_WEBDAV_PLAN.md)

[Stage 5.1 implementation](docs/STAGE_0_2_PRINTING_PLAN.md#17-server-021-rc1-implementation)

**Stage 3 accepted with agreed limitations.** All 147 automated tests passed. D1–D3 were fixed within the tested scope. Native Edge uploaded and downloaded a 128 MiB file (134,217,728 bytes). The Windows agent transferred the same file. All three SHA-256 digests matched. Manual checks confirmed role separation, two-way synchronization, conflicts, F5, Refresh, trash and restoration, and all three interface languages in the scenarios reviewed. After a server restart, the agent reconnected automatically and transferred a file.

Real Windows sign-in startup is mandatory in Stage 3.1 before v0.1 release. Disk exhaustion was simulated. The two-hour load test preceded D1–D3 fixes and will be repeated during pilot operation. On the last Ctrl+C stop, the port was free and no matching Python process was found. Normal BAT completion was unconfirmed. The cause is unknown and the author deferred a fix. See the [Stage 3 report](docs/STAGE_3_REPORT.md) and [manual acceptance record](docs/STAGE_3_MANUAL.md).

The author and architect accepted Stage 2.1 with one non-critical limitation. In the Windows agent, Ctrl+A/C/V/X still fail with the Russian keyboard layout. Use Shift+Insert to paste. The Stage 2 checkpoint is `f125101778d2d4eff19e925d57cae573e20481b7`. The v0.1 server, multilingual web interface and Windows agent are available for local testing. Printing is not yet available. See [web interface testing](docs/STAGE_1_REPORT.md), [server stabilization](docs/STAGE_1_1_REPORT.md) and [agent setup and testing](docs/STAGE_2_REPORT.md).

### Languages and contributions

English is the official repository language. The browser and Windows agent separately remember your explicit language choice. Without one, they use the first supported browser or Windows UI language. English (`en`) is the fallback alongside Russian (`ru`) and Armenian (`hy`). Changing language keeps file names and unsaved form values intact. The server console defaults to English. Set `$env:OFFICEBRIDGE_LANG = 'hy'` or `'ru'` before launch to change it.

The shared `locales/` directory contains automatically discovered UTF-8 JSON files with stable English identifiers for labels, messages, errors and logs. Run `python officebridge_i18n.py --check` from the project root without installing dependencies. See [translation instructions](CONTRIBUTING.md) to add a language via GitHub fork and pull request. See the [Stage 2.1 report](docs/STAGE_2_1_REPORT.md) for acceptance results. The author approved the Armenian interface appearance and the wording reviewed. The Armenian resources have not undergone a comprehensive linguistic review.

### Distribution and updates

The commands below are for development and local testing from source. Stage 3.1 separates development from production use. The standalone Windows agent uses PyInstaller and Inno Setup and requires no separate Python, Git or Codex installation. The server package includes an image archive, Docker Compose and operating scripts. See the [Ubuntu installation and maintenance guide](packaging/server/README.md) and [packaging report](docs/STAGE_3_1_REPORT.md). The pre-releases include signed manifests. The Windows installer has no Authenticode signature. Confirm the [certificate fingerprint](docs/STAGE_3_1_REPORT.md#manifest-signing) independently before installation. The [Linux loopback trial](docs/VPS_OFFICEBRIDGE_REPORT.md) verified the server with a configurable 5 GiB quota and 128 MiB per file. [Server 0.1.0 rc2](docs/STAGE_3_1_REPORT.md#server-rc2) passed the [Ubuntu update and rollback trial](docs/VPS_UPDATE_REPORT.md) with explicit rollback target selection. The server implements authenticated `GET /api/compatibility`. The 0.1.2 agent checks compatibility before updating.

In the [0.1.2 pilot](docs/STAGE_0_1_2_UPDATE_PLAN.md), select **Check for updates** in the installed agent or in the server administrator settings. Include release candidates only if desired. The agent offers the per-user setup wizard. The server administrator runs `sudo /opt/officebridge/current/manage.sh upgrade` on the host and confirms the version. Existing pre-releases need a one-time transition.

**Earlier rc2 checks.** The installer ran on a separate Windows 11 PC. All 211 automated tests passed. [Restricted HTTPS trials](docs/VPS_HTTPS_REPORT.md) confirmed IP filtering, certificate renewal simulation, a 64 MiB Internet round trip and a 128 MiB download. A 128 MiB Internet upload exceeded the 90-second server deadline. Stage 3.1 and Stage 4 acceptance remain open.

Stable releases will be published through GitHub Releases. The server and agent will have independent versions with API compatibility checks. Updates may be started manually in v0.1. Packages must pass integrity and authenticity checks. Programs will be kept separate from files, settings, tokens, certificates and synchronization state so updates preserve them. Data migrations require a backup. Testing will cover clean installation, upgrades and safe rollback to a compatible previous version.

### Web PDF printing in 0.2.0 RC1

Update Server first, then the Windows Agent. For source runs use the matching requirements in isolated environments. Save the connection in Agent, open **Printers** and publish only the installed queues you intend to share. **Every active user can print to these devices.** While Agent is running it processes authorized jobs automatically without asking office staff to approve each job. Pausing folder sync leaves printing active. Exit Agent to stop both workers.

In Web, open **Printers** to upload a PDF or **Print PDF** beside a shared file to submit a private snapshot. Check supported settings and follow **Print jobs**. Cancellation after dispatch is best effort. A Windows handoff does not confirm paper output. Check unknown outcomes at the device before another submission. See the [printing plan](docs/STAGE_0_2_PRINTING_PLAN.md) for security and release gates.

Users see their own jobs. Administrators see the full queue and adjust print limits in Settings. [Local acceptance](docs/STAGE_0_2_PRINTING_PLAN.md#local-rc1-acceptance) confirmed color simplex at 600 dpi and monochrome duplex on Kyocera ECOSYS M8124cidn. The Canon LBP621C also printed successfully during the pilot.

### Native Windows printing · Server 0.2.1 RC1

IPPS is off by default. Windows profile isolation remains unverified. For controlled acceptance only, verify strict Windows IPP certificate validation and use a dedicated Windows profile. The administrator enables IPPS in Settings. Under **Printers → Windows printing (IPPS)** generate a separate print password and copy the published printer address. Follow the [Windows setup instructions](packaging/server/README.md#native-windows-printing-over-ipps) for the Microsoft IPP Class Driver. Setup may require an administrator. Print from the standard application dialog. The gateway accepts PDF only and uses the existing Agent 0.2.0 RC1. Review possible duplicates in Print jobs before authorizing another copy.

### Windows network drive (Server 0.1.3 development sources)

WebDAV is off by default. Install the updated server requirements. Set `OFFICEBRIDGE_WEBDAV=1` in the server environment before starting the process. For packaged installations see the [operator guide](packaging/server/README.md#webdav). Keep the existing HTTPS origin and a trusted certificate. API 1, schema 2 and Agent 0.1.2 remain supported.

1. Check `Get-Service WebClient` and your organization's policy. In Explorer choose **This PC → Map network drive** and select an unused letter.
2. Enter the address shown in the Files view, for example `https://files.example.org/dav/`. Sign in with your OfficeBridge username and password. Never use the agent token.
3. Alternatively run `net use W: https://files.example.org/dav/ * /user:alice /persistent:no`. Replace the host, drive and login. Enter the password at the prompt. Disconnect with `net use W: /delete`.

Windows may limit transfers to 50,000,000 bytes and directory properties to 1,000,000 bytes. Keep certificate checks and Office policies enabled. The [RC1 pilot](docs/STAGE_0_1_3_WEBDAV_PLAN.md) confirmed drive mapping and direct editing in Word, Excel and PowerPoint on one Windows PC. Files and nested folders with spaces, Latin letters and Cyrillic letters worked on that PC. If saving is blocked, retain a separate local copy and use the browser to upload under a new name.

## Upgrading from Stage 1

If the server detects the old BLOB database, it stops before changing it. The regular BAT launcher does not migrate it. The author must authorize the transition separately.

Run migration only with the server stopped. Supply the directory containing `officebridge.db`. Prepare an isolated copy first. From the project root, run the following command against that copy.

```powershell
.\.venv\Scripts\python.exe -m server.migrate .\private\test-copy
```

The command changes only the specified directory. It creates a backup of the original database under `backup-stage1-…` and a new `objects` directory. Before applying it to live data, check free space and review the verification and rollback procedures in the [report](docs/STAGE_1_1_REPORT.md). A fresh installation does not require migration.

## Server 0.2.1 development sources

The server requires schema 2 and retains API generation 1 for Agent 0.1.0. Stop the old server. For an existing file-backed source installation, follow the [offline upgrade plan](docs/STAGE_5_STORAGE_PLAN.md#offline-upgrade-paths) on an isolated copy first. Use the command below after any required Stage 1 BLOB conversion. The migration verifies a sibling backup before changing SQLite. Automatic cleanup stays off after upgrade until an administrator enables it. Fresh source installs default to hourly cleanup, 1,024 MiB and 30 days. The oldest dated folders can be deleted in full before 30 days if the bin exceeds its limit.

```powershell
.\.venv\Scripts\python.exe -m server.migrate .\private\test-copy --schema2
```

## Local startup

In a prepared workspace, open `start_server.bat`. For a new copy of the project, first run the following commands in PowerShell from the project root. This procedure was tested with Python 3.12.10.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\start_server.bat
```

1. On first launch, choose an administrator login and enter a password of 12–128 characters twice. Password input is hidden. There is no default password.
2. Keep the window open. The server listens only on `127.0.0.1`. On first launch, it generates a local certificate for localhost. To configure trust in Edge, verify the generated certificate using the [instructions](docs/STAGE_1_REPORT.md#https). The server does not modify the Windows trust store.
3. Open [https://localhost:8443](https://localhost:8443) and sign in. To stop the server, press Ctrl+C in its window. Use the BAT file again to restart it.

The data, private key and certificate are in `data/`. Restrict access to your Windows account and do not publish this directory. After upgrading, stop the server and back up `officebridge.db` together with `objects`. Protect the certificate, key and configuration separately. The new database alone does not contain file contents. The Stage 1 report describes the environment variables.

## Windows agent

In the prepared environment, open `start_agent.bat`. A fresh installation from source requires Python 3.12 with Tcl/Tk and the virtual environment described in [Local startup](#local-startup). Install the agent dependency from the project root.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-agent.txt
.\start_agent.bat
```

For your first trial, use an [isolated test server and an empty local folder](docs/STAGE_2_REPORT.md#manual). Issuing a token revokes the previous token on that server. Once synchronization starts, all users of the shared folder will have access to the selected folder's contents.

1. Sign in as an administrator in the browser. Issue a token in Settings and paste it into the agent.
2. Enter the HTTPS address and select a dedicated folder outside the project. For a local self-signed certificate, select the verified `localhost.crt` from your server. Never supply the private key.
3. Click Start. The first synchronization merges files. The default interval is 10 seconds. Pause stops the cycle and lets you edit settings.
4. Keep the `.officebridge` subfolder intact. Allow additional space for the last confirmed copy, the local recycle bin and temporary files. Startup at Windows sign-in requires an explicit user choice.

## Automated tests

The full suite requires Windows and Microsoft Edge. Run these commands in the project root with `.venv` present.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
```

The tests use temporary databases and separate local ports.

## Security

Use OfficeBridge only with permission from network and data owners. Do not publish operational configurations, internal infrastructure addresses, keys, passwords, tokens or user files. The service must not allow remote command execution or access to the entire local network.

## License

OfficeBridge is licensed under the [Apache License, Version 2.0](LICENSE).

Third-party components retain their own licenses and attribution notices.
