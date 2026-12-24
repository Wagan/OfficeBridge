# OfficeBridge development plan for v0.1 and roadmap to v1.0

Project author — Vagan Sarukhanov

Basis — [Technical specification, revision 1.3](SPECIFICATION.md), including the printing roadmap agreed on 24 December 2026.

**Status.** The original v0.1 plan was submitted for approval and subsequently accepted. Stages 1, 1.1, 2, 2.1 and 3 have been accepted. The Stage 2 checkpoint is `f125101778d2d4eff19e925d57cae573e20481b7`. Stage 3.1 and Stage 4 acceptance remain open. The first [pre-releases](STAGE_3_1_REPORT.md#pre-release-source-references) are available and the pilot is underway. The [Stage 5S pilot upgrade](STAGE_5_STORAGE_PLAN.md#pilot-upgrade) to Server 0.1.1 RC1 was accepted along with the visual web interface review. Automatic cleanup was initially off after migration and was subsequently enabled in the pilot. Undated entries stay protected. See the [pre-release record](STAGE_5_STORAGE_PLAN.md#pilot-acceptance-and-pre-release). The author accepted [v0.1.2 within the agreed pilot scope](STAGE_0_1_2_UPDATE_PLAN.md#pilot-acceptance-and-remaining-limits). The author also accepted the [WebDAV pilot](STAGE_0_1_3_WEBDAV_PLAN.md). Server and Windows Agent now run 0.2.0 RC1 in the accepted pilot.

**Goal.** Provide bidirectional file exchange and remote PDF printing through one office PC. Users access files through Web or optional WebDAV and submit PDFs through Web. A single agent initiates HTTPS connections to the server. No inbound ports are needed on the office PC.

## Minimal architecture

- **Server** — Python, FastAPI and SQLite. Keep API, authorization, database and file handling modules in `server/`. Store file contents and recycle bin data outside the web root. The database holds accounts, sessions, one agent's details and token verifier, the file catalog with hashes and recycle bin markers, and the operation log. Print Schema 1 adds printer publications, queue state and limits. Keep private print bodies outside the shared file store.
- **Web interface** — HTML, CSS and JavaScript in `web/`. Users manage files, the recycle bin and their print jobs. Administrators also manage users, the Agent token, print limits and the full queue. The interface was Russian-only through Stage 2. Stage 2.1 added English and Armenian.
- **Windows agent** — Python. Keep the GUI, HTTPS client and synchronization module in `agent/`. Persist the last confirmed state locally outside the exchange folder using relative paths, object types and SHA-256. Protect the token. Run the independent print worker in the same Agent and keep its execution journal outside the synchronized tree.
- **Testing and startup** — pytest in `tests/`, Docker Compose and Nginx for Ubuntu 24.04 LTS. Only anonymized settings and synthetic test data may enter the repository.
- **Localization from Stage 2.1** — one shared `locales/` directory for language resources. Keep translated text independent of application logic and API identifiers.
- **Delivery from Stage 3.1** — separate development tools, installed components and persistent user data. Keep installation and update procedures independent of the source checkout.

## Stage 1. Server and web interface

Implement sign-in, two roles, registration of one agent with an individual revocable token, agent status and logging. Support nested directories, uploads, downloads, creation, renaming, deletion through the recycle bin and restoration. Prepare a synchronization API that checks expected state before modifying a file.

Check privileges on every request. Validate paths, names, sizes and total storage limits including the recycle bin and temporary files. Receive uploads into temporary files and publish them after SHA-256 verification. Protect passwords and tokens from disclosure.

**Acceptance.** Multiple users can access the shared folder through the browser. Regular users cannot administer access. A test client confirms token revocation. Checks prevent directory traversal, quota violations and overwriting a file that has changed. Restoring a deleted item cannot overwrite an existing item with the same name.

## Stage 1.1. Server stabilization

Move file contents from SQLite BLOBs into protected storage, retaining metadata, checksums and references in SQLite. Rehearse migration on a copy, back up before switching and verify rollback. Stream transfers, preserve quota and integrity checks, handle connection resets and check shutdown with Ctrl+C.

**Acceptance.** Verify metadata and file contents, recovery from interrupted transfers and port release. The [Stage 1 report](STAGE_1_REPORT.md) records the original implementation. The [Stage 1.1 report](STAGE_1_1_REPORT.md) records stabilization and the separately authorized migration on 17.12.2026.

## Stage 2. Windows agent and file synchronization

Provide a simple interface for connection settings, folder selection, synchronization interval and startup at Windows sign-in. Display status, errors and a log. The default comparison interval is 10 seconds.

- Compare local and server state with the last confirmed common state. Propagate one-sided changes in either direction. Update confirmed state only after verifying the result.
- Keep different edits as separate files. If one side deletes a file while the other edits it, keep the modified file and retain the deleted version in the recycle bin. If space is insufficient, stop the disputed operation and report the error.
- Do not propagate deletions if the folder is unavailable, the scan is incomplete or there is no confirmed baseline. Resume synchronization automatically after disconnection and resend any unfinished file in full.

**Acceptance.** Files, including zero-length files, and nested directories synchronize in both directions. Hashes match. Changing the interval and startup settings works. Restarting, resolving a conflict or losing the folder does not cause data loss. See the [Stage 2 report](STAGE_2_REPORT.md) for the actual test scope, manual acceptance and final adjustments.

## Stage 2.1. Multilingual support

**Accepted with one non-critical limitation.** All 95 automated tests passed. The author and architect confirmed that F5 and Refresh worked on manual retest. With the actual Russian keyboard layout, Ctrl+A/C/V/X still failed in the Windows agent. Shift+Insert worked for pasting. The author deferred further shortcut fixes until future interface work. See the [Stage 2.1 report](STAGE_2_1_REPORT.md) for the test scope and remaining uncertainties.

1. Create shared UTF-8 resources `locales/en.json`, `locales/ru.json` and `locales/hy.json`. Use English as the base and fallback language. Define stable English message identifiers independent of display language.
2. Move user-facing labels, messages, errors and log messages into the resources. Keep formatting parameters separate from translated text. Add language selection and persistence in the web interface and Windows agent. Display each language name in its own language. Keep file and directory names unchanged when switching languages.
3. Discover translation files automatically, allowing contributors to add languages without code changes. Validate file structure, UTF-8, key coverage and formatting parameters automatically against the English base. Reject executable code and unsafe HTML markup in language resources.
4. Translate existing source comments into English. Keep the main README in English. Add `README.ru.md` and `README.hy.md` with links to switch between all three editions.
5. Write `CONTRIBUTING.md` in English. Explain how to fork the GitHub project, add or correct a translation, run checks and submit a pull request.

**Acceptance.** Switch between English, Russian and Armenian in both interfaces and restart them to verify saved preferences. Test fallback for unavailable languages and missing messages. Confirm detection of a new language without source changes and rejection of invalid resources. Inspect Armenian glyphs, long labels, dialog layout, errors, log entries and terminology. Check the README links and translator workflow. Confirm that the selectors display English, Русский and Հայերեն in every interface language. Compare file and directory names before and after each switch. Include resources containing executable code and unsafe HTML in the rejection tests.

## Stage 3. Comprehensive local testing

**Accepted with agreed limitations.** All 147 automated tests passed. D1–D3 were resolved within the tested scope. The author and architect confirmed native Edge upload and download and Windows agent transfer of the same 134,217,728-byte file with identical SHA-256 across all three copies. Manual checks passed for both roles, two-way synchronization, conflicts, F5, Refresh, trash and restoration, the three interface languages in the reviewed workflows, and automatic reconnection and file transfer after server restart. The test environment was stopped and temporary certificate trust removed. See the [report](STAGE_3_REPORT.md) and [manual record](STAGE_3_MANUAL.md).

The final Ctrl+C stop freed the port and no matching Python process was found. Normal BAT completion was unconfirmed. The cause remains unknown and the author deferred a fix. Russian-layout shortcuts remain non-blocking. Disk exhaustion was simulated. The two-hour load test preceded D1–D3 corrections. Repeat extended testing during pilot operation.

**Original scope.** Run `python -m pytest -q` on a local HTTPS test installation. Verify the server, browser and Windows agent together. Test the GUI on Windows. The real sign-in check has moved to Stage 3.1.

Test denial of unauthenticated access, revocation, invalid certificates, unsafe paths and links, storage exhaustion, concurrent edits, the recycle bin, folder disappearance, connection loss and retry after losing a response. Restore the database, files and configuration from a test backup. Repeat critical user scenarios across the supported languages.

**Acceptance.** Confirm the local scenarios from Sections 3.1 and 9 of the specification that apply through Stage 3. Verify that network failures cause neither data loss nor duplicate copies and that access stays within authorized resources. Record automated and manual results separately. Resolve all blocking defects.

## Stage 3.1. Builds, installation and updates

**In progress.** Agent 0.1.0 passed initial installation on a separate Windows 11 computer. The [packaging report](STAGE_3_1_REPORT.md) records the original Server 0.1.0 build, rc2 and rc3, with 211 passing tests at rc2 and 217 at rc3. The Ubuntu VPS trial demonstrated [updates and rollback](VPS_UPDATE_REPORT.md) with explicit selection of the earlier image. Authenticated `GET /api/compatibility` is implemented. The signed 0.1.2 RC1 distributions passed verification and both initial pilot upgrades succeeded. Stable acceptance still requires the outstanding recovery, uninstall, reinstall, rollback and disabled-startup checks.

1. Separate development and operating environments. Package the Windows agent as a standalone application with an installer. Prefer PyInstaller and Inno Setup. Installation and use must require no Python, Git or Codex on the user's PC.
2. Build Docker images for the server and provide installation and update scripts with instructions. Store user data and settings separately from installed software.
3. Version the server and agent independently. Document supported API combinations and check compatibility before switching versions. Prepare stable releases for distribution through GitHub Releases.
4. Verify package authenticity and integrity before applying an update. In v0.1, users may initiate updates manually. Preserve files, settings, tokens, certificates and synchronization state. Back up before data migrations and document safe rollback to a compatible earlier version.
5. **Required before v0.1 release.** LAB 012 confirmed automatic startup of Agent 0.1.2 RC1 at Windows sign-in and automatic reconnection and synchronization once the server became available. Startup remained enabled through the restart. The author then disabled it, saved settings, closed the agent and stopped the server. Confirm no launch at the next planned restart and sign-in.

**Acceptance.** Test first installation, an update of each component and rollback in an isolated environment. Check that the installer works without development tools and that the server installation scripts work with the supplied images. Confirm rejection of corrupted or untrusted packages and incompatible API combinations. Verify backups, retained credentials, file checksums and continued synchronization after upgrading and rolling back.

## Stage 4. VPS deployment and practical trials

**Pilot in progress.** The owner and architect accepted [rc3 deployment](STAGE_3_1_REPORT.md#rc3-deployment). Installed Windows Agent 0.1.0 connected to the live server and completed the initial synchronization of approximately 1.1 GiB of office files. The first user has begun the pilot. Feedback collection covers issues and feature requests. Stable release acceptance remains open.

**Earlier trials.** The [restricted deployment](VPS_HTTPS_REPORT.md) verified Docker Compose, Nginx, external HTTPS, a Let's Encrypt renewal dry run and IP filtering. The Chrome 403 was expected when its VPN changed the source address. The owner confirmed the cause. The temporary IP restriction was subsequently lifted with approval.

A 64 MiB Internet round trip and a 128 MiB download passed. The 90-second server upload deadline prevented a 128 MiB upload on the tested connection. With rc3, a 128 MiB Internet upload and download succeeded with matching SHA-256 digests. Complete browser and installed-agent boundary, interruption and recovery trials. Retain the per-file limit. Complete Stage 3.1 and obtain approval before broader deployment. Recheck service coexistence, recovery access, capacity, backups and rollback before any change.

**Acceptance.** An office PC and a browser on different networks exchange files successfully. Verify integrity, recovery from disconnection, conflicts, the recycle bin, logs, quotas and access revocation. Existing services and networking remain operational. The author confirms the practical trial results.

## Preliminary roadmap after v0.1

- **v0.1.1 · Stage 5S** covers [storage and recycle bin management](STAGE_5_STORAGE_PLAN.md), quota warnings and practical upgrade trials. The local agent bin interface is deferred to a separate task. These trials extend the installation, update and rollback checks required for v0.1. The suffix distinguishes this maintenance work from Stage 5 in the specification, which starts the shared printing subsystem.
- **v0.1.2 · Simplified Component Updates — accepted for the pilot.** Both signed releases were discovered through GitHub Releases with RCs enabled. The [server handover](STAGE_0_1_2_UPDATE_PLAN.md#server-pilot-acceptance) preserved data and API 1 / schema 2. The author verified the Windows installer, backed up the profile and upgraded Agent 0.1.0 RC1 in place. Settings, token and shared folder were retained. Synchronization resumed without an observed bulk retransmission. The author confirmed a new file reached the server from the office PC. See [remaining limits](STAGE_0_1_2_UPDATE_PLAN.md#pilot-acceptance-and-remaining-limits).
- **v0.1.3 · WebDAV — accepted for the pilot on 24 December 2026.** The one-command signed server upgrade preserved API 1 and schema 2. The author mapped O: with Windows WebClient and verified direct editing in Word, Excel and PowerPoint, including paths with spaces. The [acceptance record](STAGE_0_1_3_WEBDAV_PLAN.md#7-pilot-acceptance) covers nested folders, Latin and Cyrillic names, other applications and the initial issue that could no longer be reproduced.
- **v0.2** introduces the shared queue and Web PDF printing. The author accepted the [remote PDF printing pilot](STAGE_0_2_PRINTING_PLAN.md#15-pilot-acceptance). The subsequent native IPPS pilot passed in v0.2.1.

Updates remain manually initiated. The 0.1.3 RC1 label used in LAB 012 identifies a test candidate only.

## Commercial direction

Explore GitHub Sponsors and voluntary contributions to support development. Offer paid support for installation, upgrades and ongoing maintenance. Evaluate **OfficeBridge Cloud** as an optional hosted service alongside self-hosting. Scope, pricing, service commitments and handling of customer data require separate decisions. The Apache 2.0 license remains unchanged. This roadmap does not enable payments, enroll the project in a program or authorize implementation.

## Stage 5. v0.2 — shared queue and Web PDF

**Local acceptance complete.** The author accepted Server and Windows Agent 0.2.0 RC1 on 24 December 2026. See the [acceptance record](STAGE_0_2_PRINTING_PLAN.md#local-rc1-acceptance). Both PDF sources, settings, queue operations, printer publication and administrator visibility passed. The product Agent automatically processes authorized work on selected printers. Per-job confirmation was confined to the lab.

1. Prove API generation 1 and schema 2 compatibility with additive Print Schema 1. Exercise signed upgrade and rollback with synthetic jobs before deployment.
2. Keep one Agent with independent print and sync workers. Publish selected queues and capabilities. Build a single format-independent queue with immutable inputs, integrity checks, a durable execution journal and explicit uncertain outcomes.
3. Accept new uploads and version-pinned PDFs from Files. Apply the [administrator limits](SPECIFICATION.md#32-v02--shared-printing-subsystem-and-web-pdf-stage-5), validate the ticket and bound PDF rendering with standard Windows controls. All active users can print on published printers. Users see their own jobs and administrators see the whole queue.

**Device coverage.** Kyocera ECOSYS M8124cidn produced color simplex output at 600 dpi and monochrome duplex output from a shared PDF. Canon LBP621C printed successfully after the author reconnected its network cable.

**Published on 24 December 2026.** [Server and Agent 0.2.0 RC1](STAGE_0_2_PRINTING_PLAN.md#14-signed-pre-releases-and-upgrade-procedure) are signed pre-releases from `b6a0931`. The packaged decoder and driver subprocess checks, license review, public downloads, manifest verification and RC discovery passed.

**Pilot accepted on 24 December 2026.** The signed Server upgrade from 0.1.3 RC1 and the office Agent upgrade from 0.1.2 RC1 through its own interface both succeeded. Settings, data, tokens, synchronization and WebDAV were preserved. The author confirmed physical PDF output on both office printers, including a remote job sent to the Kyocera over the Internet. See the [pilot record](STAGE_0_2_PRINTING_PLAN.md#15-pilot-acceptance).

## Stage 5.1. v0.2.1 — native IPPS, single-user pilot complete

**Server 0.2.1 RC1 published as a signed pre-release.** [Stage 5.1 implementation](STAGE_0_2_PRINTING_PLAN.md#17-server-021-rc1-implementation) adds an opt-in PDF-only IPPS gateway on the existing HTTPS listener. The existing Agent 0.2.0 RC1 uses the same queue and Print Protocol 1. API generation 1 and SQLite schema 2 are retained. The Web interface manages personal print credentials, published addresses and possible duplicates. The [release record and upgrade steps](STAGE_0_2_PRINTING_PLAN.md#19-signed-server-021-rc1-release) cover package verification and completed lab cleanup. The [pilot Server upgrade](STAGE_0_2_PRINTING_PLAN.md#20-pilot-server-upgrade) completed on 24 December 2026 with Agent 0.2.0 RC1 unchanged. IPPS was off at upgrade time.

**Local single-profile acceptance passed on 24 December 2026.** The [Windows 11 trial](STAGE_0_2_PRINTING_PLAN.md#18-local-native-ipps-acceptance) covered two native queues, Word, Excel, landscape orientation, two one-copy submissions for two requested copies, cached authentication and rejection after revocation. Four jobs completed at virtual sinks using Agent 0.2.0 RC1. Physical output through IPPS was outside this trial.

**[Physical pilot accepted](STAGE_0_2_PRINTING_PLAN.md#21-physical-ipps-pilot-acceptance).** The author enabled IPPS and confirmed Word output on Kyocera and Excel output on Canon from a remote Windows PC. Both original goals are met in the controlled single-user pilot, with WebDAV for shared files and IPPS for native printing. Both components remain pre-releases.

**Scope limit.** Strict TLS validation is mandatory on Windows. The [OB51 profile check](STAGE_0_2_PRINTING_PLAN.md#16-ob51-interactive-profile-check) confirmed reuse only within profile A. Execution policy blocked the launcher in profile B before submission. The server-side checks cannot establish Windows profile isolation. Limit IPPS to controlled single-user environments. Preserve Web printing if prerequisites fail.

**Before wider deployment.** Reconnect behavior still requires separate confirmation. On one shared queue, prove independent authentication from two interactive profiles, cross-owner access denial and continued printing by B after revoking A. Require these results before general rollout.

## Stage 6. v0.3 — operational improvements

Select features and measurable acceptance cases from pilot feedback. Browser conversion of additional formats remains a candidate.

## Stage 7. v1.0 — stable full release

Qualify the agreed product as a whole. Confirm security, compatibility, installation, upgrades, safe restoration and operator documentation before stable release.

## Workflow and scope

Present verification results and wait for the author's confirmation after each stage. The architect reviews decisions and results with the author. Codex implements the approved scope and reports the outcome. Installation of software, changes to network services and production deployment each require separate authorization. Only Codex performs project commits and pushes, after separate authorization from the author for the operation and agreement on the English commit message.

Follow the [authorship and language rules](../AGENTS.md). English is the official language of the public repository. Communication with the author, technical discussions and terminal summaries remain in Russian.

Multiple spaces, multiple agents per folder, complex permissions, complete version history, partial download resumption and more complex synchronization are deferred to later releases. The printing stages above follow Specification 1.3.
