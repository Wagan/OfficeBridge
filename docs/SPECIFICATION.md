# OfficeBridge
## Technical specification

**Project author** — Vagan Sarukhanov

**Original creation date** — 16.12.2026

**Last revised** — 24.12.2026

**Specification revision** — 1.3

Revision 1.3 retains the prior file and update requirements and revises the printing roadmap and acceptance criteria. The [printing plan](STAGE_0_2_PRINTING_PLAN.md) records the technical gates.

### 1. Purpose

OfficeBridge provides secure file exchange and remote printing between computers on different local networks using separate Internet connections.

The system must work without public IP addresses on client computers. It must not require a VPN to join the local networks or grant access to resources unrelated to OfficeBridge.

### 2. System architecture

The system consists of three components.

- **OfficeBridge Server** is the server application hosted on a VPS.
- **OfficeBridge Agent** is the client application installed on a Windows office computer.
- **OfficeBridge Web** provides access to files and print jobs through a standard browser.

All communication between components uses HTTPS. The agent initiates connections to the server. Client computers do not need inbound ports.

In v0.1, one Windows agent synchronizes one shared folder for a small office with the server. Multiple users access it through a browser. The architecture must allow additional office computers and printers in later versions.

Windows clients can map the existing folder through opt-in HTTPS WebDAV. With IPPS enabled, users can print directly from the standard Windows print dialog. Both use the existing server. A single office Agent runs file synchronization and printing independently.

### 3. Functional requirements

#### 3.1. Version v0.1 — file exchange

**Access and operations**

- Each user signs in with an individual account. The two roles are user and administrator. Users work with the shared folder. Administrators also manage accounts and agent access.
- The administrator registers the single agent and issues an individual revocable token. In v0.1 the agent performs exchange operations and reports its own status. Stage 5 adds printer publication and execution scoped to that same agent.
- Users can upload and download files in the browser, create, rename and delete files and nested directories, and restore deleted items from the recycle bin.
- The server displays agent status, logs file operations and limits total storage, including the recycle bin and temporary uploads.

**Bidirectional synchronization**

- The agent compares the selected local folder and its subdirectories with the server every 10 seconds by default. The interval is configurable. Verify content integrity using SHA-256.
- The agent preserves the last confirmed common file state across restarts. Propagate a change from one side only after checking for independent changes on the other side.
- Preserve both versions in a conflict. If one side edits a file and the other deletes it, retain the edited copy and keep the deleted version available in the recycle bin. If both versions cannot be preserved, suspend the operation and report an error.
- Route deletions through the recycle bin. If the local folder is unavailable or a scan is incomplete, the agent must not propagate deletions. During the first comparison or after loss of confirmed state, absence on one side does not count as deletion.
- Resume automatically when connectivity returns. Retransmit an interrupted file in full. An unverified upload must never replace the current file.
- Users may enable automatic agent startup at Windows sign-in.

**Scope.** Keep the code and database structure as small as the requirements allow. Defer multiple exchange spaces, multiple agents per folder, complex permission hierarchies, complete version history, partial download resumption and complex synchronization protocols.

#### 3.2. v0.2 — shared printing subsystem and Web PDF, Stage 5

- Publish only locally selected office queues and their supported settings. Bind each publication to a persistent Agent identifier independent of its revocable credential. Do not accept client-supplied device addresses or commands.
- All active users can submit to any published printer. Users see only their own jobs. Administrators see the entire queue and configure limits. No individual printer grants are required.
- Accept both a new PDF upload and an existing PDF selected in Files. Bind the submission to the authorized version at send time. Subsequent replacement, rename, recycling or deletion cannot change the queued document. Reject a stale selection explicitly.
- Use one format-independent queue for Web and IPPS requests. Seal the content digest, length, format, owner, destination and ticket. Verify integrity before dispatch. Report progress, failures and uncertain outcomes. Never automatically repeat a potentially submitted job after reconnect or restart.
- Offer supported media, orientation, copies, color or monochrome, duplex and 300 or 600 dpi only where driver capabilities and resource measurements permit. Bound PDF execution with standard process isolation and resource controls.
- Initial administrator-adjustable limits are 128 MiB per PDF, 500 pages, 99 copies, 1,000 impressions, 50 waiting jobs, a separate 1 GiB print quota, 24 hours waiting time and 30 days of history. Apply all limits together. One printed side counts as one impression per copy.
- Retain API generation 1 and extend schema 2 with independently versioned print schema 1 only after proving backward compatibility and safe upgrade and rollback. If this fails, obtain approval for a migration path before release.

#### 3.3. v0.2.1 — native Windows printing, Stage 5.1

Expose the same published queues over authenticated IPPS on HTTPS port 443. Target standard Windows Print dialogs without a browser, manual PDF conversion, VPN or extra remote client software. Require verified server identity, authenticated users, supported document formats and reliable queue selection. Document any necessary administrative provisioning. Keep Web PDF available if the native path is blocked.

#### 3.4. v0.3 — operational improvements, Stage 6

Prioritize extensions from pilot evidence. Additional browser formats such as DOCX, XLSX and images require a separate scope decision.

#### 3.5. v1.0 — stable release, Stage 7

Qualify the complete agreed feature set for stable operation, including security, interoperability, updates, recovery and documentation.

### 4. User interface

The web interface must provide the following sections.

- Files
- Printers
- Print jobs
- Agent status
- Settings
- Operation log

In v0.1 the recycle bin is available under Files. In v0.2, Printers supports PDF upload, Files offers printing of a selected PDF, Print jobs follows the visibility rules in section 3.2 and Settings exposes administrator limits.

In v0.1 the Windows agent must provide a simple graphical interface for configuring the connection, selecting the local folder, setting the synchronization interval, enabling or disabling startup at sign-in, and viewing connection status, errors and the event log. Printer selection is introduced in v0.2.

The initial interface delivered through Stage 2 is in Russian. The architecture must support subsequent localization.

#### 4.1. Stage 2.1 — multilingual support

- Support English (`en`), Russian (`ru`) and Armenian (`hy`). English is the base language for resource keys and the fallback if the selected language or an individual translation is unavailable.
- The web interface and Windows agent must each offer language selection, save the choice and restore it on subsequent visits or launches.
- Show each language name in its own language, initially English, Русский and Հայերեն. Switching languages must leave user file and directory names unchanged.
- Language resources must contain no executable code or unsafe HTML markup. Treat translations as data and validate them before use.
- Maintain one shared `locales/` directory with UTF-8 JSON files, initially `en.json`, `ru.json` and `hy.json`. Move user-facing labels, messages, errors and log messages into these resources.
- Use stable English identifiers for messages and formatting parameters. The language selected for display must not change program behavior or the identity of an event. Keep variable values distinct from translated text.
- Discover available translations automatically. Adding a valid resource file must make another language available without source code changes.
- Automatically check JSON encoding and structure, key sets against English, and the names and consistency of formatting parameters. Report missing, unexpected or invalid entries. English fallback at runtime must not conceal validation failures.
- Check Armenian glyph rendering, label length and layout in both interfaces. Review terminology for accuracy and consistency across languages.
- Support external translators through GitHub forks and pull requests. During Stage 2.1, prepare an English `CONTRIBUTING.md` explaining the translation workflow, validation and submission process.

### 5. Technology stack

| Component | Technology |
|---|---|
| Server operating system | Ubuntu 24.04 LTS |
| Server application | Python / FastAPI |
| Database | SQLite |
| Web interface | HTML / CSS / JavaScript |
| Windows agent | Python |
| Print subsystem | Windows Print Spooler / pywin32 |
| Communication | REST API and WebDAV over HTTPS, opt-in IPPS on port 443 |
| Deployment | Docker Compose / Nginx |
| Version control | Git / GitHub |
| Development and testing | Codex / pytest |
| Windows application and installer builds | PyInstaller and Inno Setup preferred for Stage 3.1 |

Select additional libraries during development and justify their use.

### 6. Security requirements

The system must provide the following safeguards.

- Use HTTPS and always verify the server certificate and host name.
- Store passwords and tokens securely. Keep secrets out of logs and reports.
- Check user or agent permissions for each operation, including downloads and restoration from the recycle bin.
- Isolate file storage from system directories.
- Validate file names, paths and sizes. Both the server and agent must prevent access outside authorized folders, including through links.
- Prohibit remote execution of arbitrary commands.
- Log significant operations.
- Allow user and agent access to be revoked.
- Provide configurable storage limits and temporary file cleanup.
- Back up data and configuration.

Use the service only within agreed information transfer rules.

The public repository must contain no passwords, keys, tokens, operational configurations or details of users' actual network infrastructure.

### 7. Deployment requirements

The server must support installation on a VPS with the following minimum resources.

- 2 vCPUs
- 2 GB of RAM
- 10 GB of free disk space

Determine the storage allowance for user files separately.

OfficeBridge deployment must not disrupt existing server applications, VPNs, routing or network services.

All connection parameters must be configurable through configuration files or environment variables.

#### 7.1. Stage 3.1 — builds, installation and updates

Keep the development and operating environments fully separate. Program files must be separate from user data and settings so that installing or replacing software preserves operational state.

- Deliver the Windows agent as a standalone application with an installer. End users must not have to install Python, Git or Codex. PyInstaller and Inno Setup are the preferred build tools.
- Deliver the server as Docker images with instructions and scripts for both installation and updates.
- Version the server and agent independently. Document compatible API versions and check compatibility before switching components. An incompatible combination must not put existing data at risk.
- Publish stable versions through GitHub Releases. Verify both the integrity and authenticity of update packages before applying them. Reject invalid or untrusted packages.
- Preserve files, settings, tokens, certificates and synchronization state during upgrades. Back up data before any migration.
- Support safe rollback to a compatible previous version, including recovery of the data and settings it requires. Test fresh installation, upgrade and rollback.
- Manually initiated updates are sufficient for v0.1. An automatic update service is not required.

### 8. Development process

The [development plan](DEVELOPMENT_PLAN.md) retains the four original main stages of v0.1 and adds the intermediate stages in the sequence below. Stage numbers are distinct from product versions and specification sections.

| Stage | Version | Deliverable |
|---|---|---|
| 1 | v0.1 | Server and web interface |
| 1.1 | v0.1 | Server stabilization and migration of file contents |
| 2 | v0.1 | Windows agent and file synchronization |
| 2.1 | v0.1 | Multilingual support |
| 3 | v0.1 | Comprehensive local testing |
| 3.1 | v0.1 | Builds, installation and updates |
| 4 | v0.1 | Deployment on the VPS and practical trials |
| 5 | v0.2 | Shared print queue, Agent execution and both Web PDF sources |
| 5.1 | v0.2.1 | Native Windows printing through IPPS, single-user pilot accepted |
| 6 | v0.3 | Improvements selected from operational evidence |
| 7 | v1.0 | Stable full release |

After each stage, the author verifies the working result and confirms progression. Access to the VPS and deployment require separate authorization after local testing and agreement on backups, coexistence with existing services and rollback.

OfficeBridge is an international open-source project of Magnetoring LLC (Armenia). OfficeBridge is licensed under the [Apache License, Version 2.0](../LICENSE). English is the official language of the public GitHub repository, including documentation, technical reports, source comments, commit messages, release descriptions and contributor instructions. Code identifiers and language resource keys must be in English. Stage 2.1 will translate existing source comments and add `README.ru.md` and `README.hy.md` with language switching links alongside the English `README.md`. Application text follows Section 4.1. Communication with the author, technical discussions and terminal summaries remain in Russian.

The author, architect and Codex follow the workflow and authorship standard in [AGENTS.md](../AGENTS.md). Only Codex performs project commits and pushes, with separate authorization from the author for the operation and an agreed English commit message.

### 9. Acceptance criteria

**v0.1.** Verify every function in Section 3.1 and applicable requirements in Sections 4–7. Across different networks, demonstrate bidirectional exchange of files and nested directories, identical SHA-256 hashes and automatic recovery after connection loss. Separately test both roles, token revocation, storage limits, preservation of both conflicting versions, recycle bin restoration and suppression of propagated deletions when the folder is unavailable.

**Stage 2.1.** Both interfaces retain the chosen language and fall back to English. A new valid translation is discovered without code changes. Automated checks identify invalid files, key mismatches and invalid formatting parameters. Verify Armenian text, layout and terminology. Check the translator instructions and links between README editions. Verify that language names remain in their native languages and that switching languages preserves every user file and directory name. Check that validation rejects executable code and unsafe HTML markup.

**Stage 3.1.** Demonstrate clean installation without development tools on the user's PC, installation of the server images, compatible upgrades and safe rollback. Confirm preservation of data and credentials, rejection of untrusted or corrupted updates, API compatibility checks and pre-migration backup.

**v0.2, Stage 5.** Print both a new upload and a selected shared PDF on published office printers. Confirm snapshot integrity after changing the source, limits, visibility, job status, independent sync and recovery without automatic duplicate output.

**v0.2.1, Stage 5.1.** Demonstrate secure native printing from Windows applications with both queues, accurate settings, per-user identity and supported formats. Record required privileges and client policies.

**Stage 5.1 complete for the controlled single-user pilot.** The [physical pilot](STAGE_0_2_PRINTING_PLAN.md#21-physical-ipps-pilot-acceptance) confirmed Word and Excel output on two office printers with strict IPP TLS validation. The pilot met both original goals by providing remote file access via WebDAV and native printing via IPPS. Windows cross-profile credential isolation remains unverified.

**v0.3, Stage 6.** Verify the separately approved improvements against real usage cases.

**v1.0, Stage 7.** Pass the agreed full-product compatibility, security, deployment, recovery and usability criteria.

At every stage, verify that unauthorized access to files, printers and other system resources is impossible.
