# OfficeBridge v0.2 and v0.2.1 printing plan

```
Author: Vagan Sarukhanov
Company: Magnetoring LLC (Armenia)
Email: vagan@magnetoring.am
Date: 24.12.2026
```

**[Physical IPPS pilot accepted](#21-physical-ipps-pilot-acceptance)** with Server 0.2.1 RC1 and Agent 0.2.0 RC1 in a controlled single-user environment. The earlier [Web PDF pilot](#15-pilot-acceptance) covered both office printers.

**Architecture agreed on 24 December 2026.** Keep one Agent with independent print and file workers, a format-independent Web/IPPS queue and a shared execution path. Provide both PDF sources in v0.2. Native IPPS is conditional in v0.2.1. See [the strict TLS follow-up](#11-strict-windows-11-ipps-follow-up) and [local v0.2 implementation](#12-local-v02-implementation-and-operator-contract) for the current decision.

Baseline [bf67b8b](https://github.com/Wagan/OfficeBridge/commit/bf67b8be5ac314a382420e66efebac34ee9284b3) includes the accepted WebDAV pilot. Server 0.1.3 RC1, Windows Agent 0.1.2 RC1, API generation 1 and SQLite schema 2 were the pre-upgrade baseline. The agreed roadmap is recorded in [Specification 1.3](SPECIFICATION.md) and the [development plan](DEVELOPMENT_PLAN.md). It authorizes no installation, deployment or printing.

## 1. Feasibility and the decision boundary

The intended remote experience is to add each authorized printer once, then use **File → Print** in any application that uses Windows printing. The user should need no browser, PDF export, VPN, network bridge or OfficeBridge client on that PC. Two office color laser printers remain behind one signed-in Agent. Their actual models, installed options and supported combinations have not been verified.

| Question | Evidence and consequence |
|---|---|
| Can Windows provide the client? | [Microsoft documents inbox Mopria support from Windows 10 21H2](https://learn.microsoft.com/en-us/windows-hardware/drivers/print/end-of-servicing-plan-for-third-party-printer-drivers-on-windows). Windows 11 also has the Microsoft IPP Class Driver. Limit trials to supported, patched editions. Use Windows 11 first. Defer Windows 10 until a specific need is established. A custom virtual printer has no implied Mopria certification or guaranteed acceptance. |
| Can users add it themselves? | [Add-Printer -IppURL](https://learn.microsoft.com/en-us/powershell/module/printmanagement/add-printer?view=windowsserver2025-ps) supports directed discovery. Try the Windows manual IPP printer wizard or the cmdlet with the complete URL under the intended standard account. Verify which form preserves the path and port. Discovery by hostname alone may select a default path. No cross-network multicast discovery is assumed. |
| What permissions apply? | Require the local Spooler, an available inbox driver, permission to add a queue and Print permission on it. Installation may require IT provisioning, especially if a driver must be staged. Test printing as an ordinary user after provisioning. On the office side, the Agent account needs use of each selected installed queue and access to its own job status. Do not grant printer administration by default. |
| Which policies matter? | Check effective GPO/MDM restrictions on adding printers, driver installation, allowed devices, outbound HTTPS, proxy authentication, certificate trust and [IPP policies](https://learn.microsoft.com/en-us/windows/client-management/mdm/policy-csp-printers) including RequireIppsPolicy and ConfigureIppTlsCertificatePolicy where available. [Windows protected print mode](https://learn.microsoft.com/en-us/windows/modern-print/windows-protected-print-mode/windows-protected-print-mode) targets compatible Mopria devices and can remove incompatible queues. Inspect it on both PCs without toggling it. Never loosen Point and Print, TLS or device policy. |
| Can the existing HTTPS site host IPPS? | Yes at the HTTP transport level. [RFC 7472](https://www.rfc-editor.org/rfc/rfc7472.html) defaults IPPS to **631**. Advertise the explicit URI `ipps://print.example.org:443/ipp/printers/<id>`. The underlying HTTPS POST uses that path on 443. Use the existing trusted DNS name, SAN, full chain, TLS 1.2/1.3, SNI and verified upstream TLS. Validate trust and proxy reachability in the spooler's context. Browser or WebDAV success is insufficient. |
| Is authenticated driverless printing proven? | **Partially.** The [native trial](#10-native-windows-11-ipps-trial) confirmed Basic authentication for job operations and PDF delivery on both queues. The tested driver accepted an invalid server certificate. Production IPPS remains blocked pending strict TLS validation and separate Windows profile checks. |

### Authentication is the first gate

[IPP semantics](https://www.rfc-editor.org/rfc/rfc8011.html#section-5.4.2) describe authentication per advertised URI. [Microsoft's overview](https://learn.microsoft.com/en-us/windows/modern-print/windows-protected-print-mode/more-information-on-windows-protected-print-mode-for-enterprises-and-developers) describes HTTP-based IPP. Neither establishes that the inbox driver will prompt, retain and replay arbitrary OfficeBridge credentials for every operation. A [reported Basic challenge failure](https://learn.microsoft.com/en-us/answers/questions/2125247/windows-11-ipp-class-driver-basic-auth-support) is a caution, not a support matrix.

1. The native trial showed that a Basic challenge during discovery prevented installation on the tested host. For the next approved test expose only minimal, non-sensitive Get-Printer-Attributes metadata on an explicitly selected queue. Authenticate all jobs and job queries, including Validate-Job, with HTTP 401 Basic only inside strictly verified TLS. Never permit anonymous printing or anonymous job enumeration. If printer metadata must also be confidential, block this provisioning method until a secure alternative is proven.
2. If supported, prefer a separately revocable, high-entropy print credential scoped to one active user and the published set. Store only a verifier, use the Windows credential mechanism if actually supported and approved, rate-limit failures and redact headers. Keep web cookies, Agent bearer tokens and print credentials disjoint. Never put secrets in URLs, printer names, job attributes or command lines.
3. Digest needs suitable credential material and client support. Negotiate requires an appropriate identity infrastructure. Client certificates require provisioning and proof of selection and user binding. OAuth/Universal Print entails compatible infrastructure and identity flows. None follows from the existing password hashes or HTTPS certificate. Job PINs, source addresses, queue UUIDs and `requesting-user-name` cannot establish identity.
4. If Windows cannot authenticate reliably or leaks access across users, **stop native rollout**. Retain v0.2 Web PDF. Seek a separate decision on managed provisioning or an optional client. No anonymous printing, direct office ports or network tunnels.

## 2. One service, two submission paths

```text
Web session -> HTTPS /api/print/...    -> PDF input  ─┐
Windows     -> IPPS /ipp/printers/<id> -> IPP input  ─┴─> authorization and durable queue
                                                                   ^
                                                    outbound HTTPS polling and acknowledgements
                                                                   |
                                          one Agent -> bounded worker -> local Windows queues
```

Keep Nginx, Uvicorn, FastAPI, SQLite and the existing protected data volume. No CUPS scheduler, second database, external broker, inbound Agent port or remote arbitrary printer URI. File sync and WebDAV remain independent.

### IPP ingress and component selection

- The [proxy template](../packaging/server/nginx.conf.example) preserves the URI, uses HTTP/1.1 upstream and disables request buffering. Reuse its TLS, host checks and streaming. Keep the public and backend host allowlist, reject redirects and ambiguous targets. Bound total time, idle time, attribute count, nesting, lengths and streamed bytes, including chunked requests. Check actual disk reserve and the current 128 MiB proxy limit before enlarging any payload budget. Do not raise global limits for printing.
- [server/app.py](../server/app.py) requires `X-OfficeBridge: 1` for POST. Windows cannot be assumed to set it. Dispatch only exact IPP routes to a dedicated ASGI handler before the browser POST guard, following the [DAV gateway pattern](../server/webdav.py). Keep all existing API protections. Enforce HTTPS, expected authority, POST, `application/ipp`, no browser session or cross-origin form access and independent print authentication. Never synthesize the browser header in Nginx. Match the body printer/job URI to the authorized route.
- [RFC 8010](https://www.rfc-editor.org/rfc/rfc8010.html) defines binary attributes followed by document bytes. Prefer an isolated, bounded adapter using [OpenPrinting libcups ippReadIO/ippWriteIO](https://openprinting.github.io/cups/doc/cupspm.html) for parsing and serialization. Evaluate the pinned Linux ABI, callback boundary, malformed input handling, timeouts, memory and native dependencies before adoption. Keep unconsumed document bytes when an HTTP chunk crosses the attribute boundary. Never search for the first 0x03 byte. Use HTTP status for transport/authentication errors and binary IPP responses with matching request IDs and IPP status for operation results.
- Compare [PAPPL](https://github.com/michaelrsweet/pappl) or [ippeveprinter](https://github.com/OpenPrinting/cups/blob/master/tools/ippeveprinter.c) as a reference endpoint and [ipptool](https://openprinting.github.io/cups/doc/man-ipptool.html) for interoperability. A second spooler with its own jobs, listeners and persistence complicates ownership and recovery. [pyipp](https://pypi.org/project/pyipp/) is a client. [ippserver](https://pypi.org/project/ippserver/) is a prototype candidate pending maintenance, streaming, collections and protocol review. Prefer proven codecs over writing a full IPP stack. If the codec approach fails, reassess PAPPL before adding infrastructure.
- Prove Get-Printer-Attributes, Validate-Job, Print-Job and Create-Job + Send-Document, Get-Job-Attributes, Get-Jobs and Cancel-Job. Add other operations only as required by the chosen profile and captures. Support one document per job initially, require final document, expire empty reservations and reject unsupported multi-document requests before dispatch. Disable Print-URI and Send-URI to prevent arbitrary fetches. Validate-Job and discovery have no printing side effects.
- Advertise tested versions, operations, stable printer UUID and URI, security/authentication, state/reasons, formats, supported/default media, resolutions, sides, copies, color and raster attributes. Return only accessible jobs and minimal metadata. Scope numeric IPP job IDs and job URIs to the printer and persist their link to internal IDs. Validate attribute fidelity and report unsupported combinations explicitly.

## 3. What Windows sends

Microsoft describes client-side rendering to **PWG Raster or PDF** and [Windows 11 conversion APIs](https://learn.microsoft.com/en-us/uwp/api/windows.graphics.printing.workflow.printworkflowpdlconversiontype) also expose PCLm. These are capabilities, not a promise about a particular queue. The original DOCX/XLSX and the spooler's internal XPS/EMF representation are not the assumed wire format. [IPP Everywhere](https://www.pwg.org/ipp/everywhere.html) requires PWG Raster and, for color, JPEG JFIF, with other profile requirements including discovery. A PDF-only endpoint is an experiment, not a claim of conformance.

| Observed or negotiated format | Agent decision |
|---|---|
| `application/pdf` | Reuse the Web PDF renderer after type and structural checks. First try PDF-only advertisement in the lab. |
| `image/pwg-raster` | If required, use a reviewed [CUPS raster reader](https://openprinting.github.io/cups/doc/api-raster.html) or equivalent with a verified Windows build. Decode bounded rows/bands to GDI. Check page dimensions, DPI, compression, channels, line sizes, color space and duplex backside transforms. Require a feasible Windows package before enabling. |
| `image/jpeg` | Add a bounded decoder only if needed for the selected color profile. Verify dimensions, orientation, color and pixel limits. |
| PCLm, URF, XPS, proprietary PDL or unspecified bytes | Do not advertise or guess. Reject unsupported formats. PCLm needs separate validation even if PDF-like. Never forward untrusted raw data to a driver. |

Capture only synthetic job attributes, type, header classification, lengths and job transitions during approval trials. Vary advertised capabilities one at a time. Compare actual content with document-format, resolution, page count, orientation and copies. A rasterized A4 RGB page at 600 dpi is about 100 MiB uncompressed. Compression is data dependent. If the native job exceeds ingress or storage budgets, reject it explicitly and revisit scope. Keep the data model format-neutral from v0.2.

## 4. Office execution and capability publication

**Recommended first path.** A worker of the existing interactive Agent renders a PDF with [pypdfium2/PDFium](https://pypdfium2.readthedocs.io/en/stable/python_api.html) and transfers flattened DIB bands through GDI to the selected Windows driver. This keeps fonts and layout independent of installed Office applications. It trades vector fidelity and spool size for consistent driver coverage. Do not rely on ShellExecute print verbs, file associations, default-printer changes, unattended dialogs or arbitrary command lines.

1. Enumerate local and connected queues for the Agent account with EnumPrinters level 4, then query selected queues off the UI thread. Allow explicit selection of the two physical queues only. Exclude file, fax, virtual, redirected, OfficeBridge and interactive output destinations. The local operator confirms the mapping. A server job cannot supply a Windows queue name, port, path or driver.
2. Assign a persistent random Agent ID independent of the rotating bearer secret. Bind the existing single registration under administrator control. Give each selected queue a stable local ID and server publication ID scoped to that Agent. Keep local mapping and a driver/port fingerprint private. On replacement, unexplained rename, profile loss or identity mismatch pause for local re-binding. Publish only a display label, normalized capabilities, capability revision and timestamps. Enforce local selection and server publication. Every active user may print on all published printers. Show stale/offline states and stop new claims when unpublished.
3. Use [DeviceCapabilitiesW](https://learn.microsoft.com/en-us/windows/win32/api/wingdi/nf-wingdi-devicecapabilitiesw), GetPrinter and [DocumentPropertiesW](https://learn.microsoft.com/en-us/troubleshoot/windows/win32/modify-printer-settings-documentproperties). Query size, preserve the entire private DEVMODE tail, edit a per-job copy, merge with DM_IN_BUFFER and DM_OUT_BUFFER without prompts and compare the resulting values. Recheck combinations at execution. If capabilities are ambiguous, narrow the offered options or evaluate PrintCapabilities/PrintTicket for that driver. Never apply persistent settings.

| Canonical ticket | IPP mapping | Windows verification |
|---|---|---|
| Media keyword and dimensions | media or media-col | Match DC_PAPERS, DC_PAPERNAMES and DC_PAPERSIZE by index and tenths of mm. Map to dmPaperSize locally. Reject conflicting dimensions. |
| Portrait / landscape | orientation-requested | dmOrientation and printable geometry. Account for PDF rotation and already oriented raster exactly once. |
| Copies | copies | DC_COPIES and dmCopies. Bound count. Use one copy per already expanded stream. Do not multiply in both renderer and driver. |
| Color / monochrome | print-color-mode | DC_COLORDEVICE and dmColor. Verify driver result and physical output. |
| Simplex / long edge / short edge | sides | DC_DUPLEX and dmDuplex, then check binding in both orientations. Reject unsupported combinations. |

4. Validate file identity, page count, geometry, DPI, decompressed pixel budget, total impressions and timeout before submission. Reject malformed, encrypted, unsupported or policy-restricted documents. Disable script, external resource and attachment handling. Use a short-lived renderer with a restricted Windows token, a narrow inherited handle list, private temporary ACLs and a Windows Job Object with process count, memory and kill-on-close limits. Apply a wall-clock watchdog and bounded pipe output. Job Objects alone do not deny network access. Verify an appropriate built-in restricted execution profile before untrusted input. Avoid a new service, VM or custom sandbox. Keep printer access and Agent secrets outside the decoder. Serialize PDFium calls because it is not thread-safe.
5. Use CreateDC with the validated DEVMODE, GetDeviceCaps for printable extent and physical offsets, [StartDocW](https://learn.microsoft.com/en-us/windows/win32/api/wingdi/nf-wingdi-startdocw), StartPage, StretchDIBits, EndPage and EndDoc. Check all returns, release handles and attempt AbortDoc on partial failure. Use a short opaque job label. No output filename. Track the returned spool ID with queue, label and time via GetJob/EnumJobs. [JOB_INFO_2](https://learn.microsoft.com/en-us/windows/win32/printdocs/job-info-2) can report printed before paper exits. Display spooler evidence separately from physical confirmation.
6. Offer 300 and 600 dpi only when supported and measured within budget. Start with 300 dpi for A4, fit proportionally inside the printable area, white background, explicit clipping and no implicit second scaling. A 2480 × 3508 BGRA bitmap is about 33 MiB, 4961 × 7016 about 133 MiB. A 256-row band at 4961 pixels is about 4.8 MiB before decoder/driver overhead. Render clipped bands at the final scale without a whole-page intermediate. Check seams, small text, embedded fonts, color, margins and peak memory. Permit 600 dpi only after measurement. Never retain all pages in memory.

**Alternatives.** Windows.Data.Pdf with WinRT reduces external runtime payload but needs a desktop interop, rendering and packaging trial. Native printer PDF pass-through is an option only for explicitly verified devices with adequate ticket and status handling. A raster path may lose vector detail. Do not bundle an external viewer, Office automation, Ghostscript or MuPDF by default. Review the latter engines' AGPL/commercial terms before considering redistribution.

**Dependency and release review.** [pywin32](https://pypi.org/project/pywin32/) supplies spooler bindings. Use narrow documented Win32 calls for gaps. [pypdfium2](https://github.com/pypdfium2-team/pypdfium2/blob/main/README.md) provides Python bindings and binary wheels. PyPI metadata showed pywin32 312 (PSF) and pypdfium2 5.16.0 (Apache-2.0/BSD-3-Clause plus dependency licenses) for the current 64-bit Python 3.12 target. These were evaluated in the separate lab below. Product dependency selection remains open. PDFium has BSD-style and third-party notices. Prefer a build without V8/XFA. Review actual DLLs, bundled fonts, codecs and runtimes, including possible libgcc obligations. [CUPS](https://openprinting.org/cups/) uses Apache-2.0 with an exception. Verify exact libcups, PAPPL and platform dependencies separately. The Python alternatives declare MIT (pyipp) and BSD2 (ippserver). Permissive top-level terms appear compatible with OfficeBridge's Apache-2.0 distribution subject to artifact review.

Before adoption pin hashes, check vulnerabilities and provenance, inventory transitive licenses, retain LICENSE/NOTICE, copyrights and any corresponding source or relinking instructions. Package only required Python modules, pywintypes, renderer DLL and notices with PyInstaller/Inno Setup. Check safe DLL search paths, frozen child startup and clean-machine execution without Python or admin registration. For Linux verify amd64 ABI, image growth, notices and reproducibility in the current offline assembly process. Never redistribute office drivers.

## 5. Durable queue and failure contract

### Ownership and immutable input

- Suggested additive tables in the current SQLite database are print_meta, print_agents, print_printers, print_jobs, print_attempts and print_events. Use unique constraints for publication IDs, owner/submission keys, per-printer IPP job numbers and attempt sequence numbers. Separate immutable submission fields from mutable state and append-only audit events.
- Seal job UUID, protocol and owner ID, submission key, target Agent/printer IDs, capability version, validated effective ticket with explicit defaults, MIME type, length, SHA-256, timestamps and expiry. Use a server-generated private blob ID. A changed document, target or setting requires a new job. No cross-user hash deduplication. Recheck authorization on submission, read, cancel, download and execution permit. Every active user sees all published printers and only their own jobs. Administrators see the entire queue. This does not grant payload download rights. Apply the same rules to IPP queries. No per-user printer permission matrix.
- Stream uploads to a private staging directory under the protected data volume. Reserve a separate quota and shared free-space floor. Check counts, size, signature/type, digest and path safety. Flush and atomically rename on the same volume before committing visibility. Sweep abandoned reservations and verified orphans after a grace period. A missing or corrupt referenced blob blocks execution. Never use the synced folder, DAV namespace, recycle bin or the file object directory, whose [cleanup](../server/objects.py) follows file references. Apply the following submission contract in v0.2.

| PDF source | Snapshot and authorization |
|---|---|
| New Web upload | Stream directly to private staging, compute length and SHA-256 and validate the PDF. Do not create a shared file implicitly. |
| Existing PDF selected in Files | Send the entry ID and expected revision or digest. Under a short consistent read, check active user, visibility, live entry and expected version. Open the protected immutable object, reserve space and copy into private staging outside the transaction. Recheck the selection and permission at commit. A stale selection returns a conflict. Pin the verified private copy before acknowledging. |

A later rename, replacement, move to trash or purge cannot change a sealed job. Cancellation and account revocation still apply. The private copy avoids coupling print retention to file garbage collection. Charge it to the print quota.

### Administrator limits

These are provisional, editable server settings. Validate numeric bounds, audit changes and display effective limits before submission. Enforce all limits together at reservation and sealing. Lower limits block new excess work without silently truncating accepted jobs.

| Control | Initial value | Accounting |
|---|---:|---|
| PDF bytes | 128 MiB | Both Web sources. Account for IPP framing separately. |
| Pages | 500 | Validate actual document count in the restricted renderer. |
| Copies | 99 | Further limited by the selected driver. |
| Impressions | 1,000 | Printed sides × copies, counting client-expanded pages once. Duplex saves sheets. |
| Waiting jobs | 50 | Queue-wide bound including pending reservations. |
| Print storage | 1 GiB | Include staged, reserved and retained bodies without double charging. Preserve disk headroom for sync, database, temporary output and backups. |
| Waiting time | 24 hours | Expire undispatched work only. Never recycle uncertain attempts. |
| History | 30 days | Retain minimal status and audit metadata. Purge finished payloads promptly. Keep unresolved identifiers until reconciled. |

For example, 500 pages × 2 copies reaches the impression limit. A third copy must fail. The current Nginx 128 MiB body cap permits a raw 128 MiB upload, but multipart or IPP framing adds bytes. Prefer raw PDF POST with a separate metadata reservation. If necessary, agree a bounded per-route framing allowance. Protect caches with local ACLs and document independent OS, device and backup retention.

### Submission, execution and recovery

| Boundary | Durable rule |
|---|---|
| Receive → queued | Web uses a random submission key scoped to owner. Same key and same immutable request returns the original job, mismatch returns conflict. IPP Create-Job allocates a pending reservation. Seal once on Send-Document. A replay against the same sealed job cannot enqueue again. |
| Queued → leased | Short SQLite conditional update with owner/Agent checks, expiry, attempt number and unpredictable lease token. Use server time and renew while downloading. No network or rendering inside DB transactions. FIFO per printer with fair selection across healthy printers. |
| Leased → ready locally | Download by Agent-only HTTPS, validate size and SHA-256, recheck local binding, capabilities, quota and preflight. A lost lease before permission can be reassigned. A stale worker cannot obtain permission. |
| Ready → dispatch authorized | Atomically check current lease, revocation, cancellation and printer revision, then commit a single-use attempt identity on the server. Agent durably records intent in its local SQLite journal before StartDoc. Never reassign an authorized attempt on timeout. A repeated permit response must never repeat StartDoc. |
| Spooling → submitted → observed outcome | Immediately journal the returned spool ID. Record EndDoc and status evidence. Deliver idempotent, monotonically numbered acknowledgements from a durable outbox. Match queue, attempt label and job ID because spool IDs are reusable. |
| Interruption or uncertainty | Retry transfers and acknowledgements with bounded backoff and jitter. After possible submission, reconcile the local journal and spooler before acting. Missing evidence, a crash between calls, lost journal, partial pages or a disappeared job yields **outcome unknown**. Block automatic resubmission. A human may authorize a linked new job after checking output. |
| Cancel / revoke | Cancel atomically before dispatch. After authorization request best-effort spooler cancellation only for a verified matching job. Report cancellation pending or unknown if output may have started. Revocation prevents new permits and downloads. It cannot retract paper already printed. |

Exactly-once physical output cannot be guaranteed across SQLite, Windows and a printer. Guarantee at most one automatic handoff per authorized attempt with a single local executor and a durable unique intent. On reboot, replay status only for an existing intent. Keep the journal outside the sync tree through updates. A reinstalled Agent must reconcile pending attempts before taking work.

IPP request-id is correlation, not an idempotency key. For Print-Job retries after a lost response use a proven stable client identifier if present. Otherwise hold possible duplicates by owner, queue, ticket and content hash within a bounded retry window for explicit resolution. Never silently discard intentional identical jobs. Verify the actual Windows retry pattern before enabling this operation. Map queued to pending, leased or dispatching to processing, unresolved to processing-stopped with a reason, failure to aborted and confirmed cancellation to canceled. Use completed only with supported completion evidence and expose the qualification in Web status.

### Isolation from file exchange

[Agent desktop](../agent/desktop.py) currently starts the sync loop and [office_sync.py](../agent/office_sync.py) sends its heartbeat. Give printing a separate bounded worker, HTTP client, backoff, stop event, status clock and UI events under the same Agent. No wait on a folder scan, shared sync revision, upload lock or file conflict resolution. A paused or missing folder must not stop printing. Printer errors must not block sync. Pause both deliberately for shutdown, token replacement and upgrade. The Agent is offline when its interactive process is absent.

Use additive HTTPS endpoints for capabilities, publications, user job submission/status/cancel, Agent claim/renew/content/permit/events and reconciliation. The current [identity helper](../server/app.py) permits a session fallback with agent=True. Require a verified Agent bearer and matching server-side binding **exclusively** on worker routes. Browser requests retain the session and origin/header checks. Do not expose print payloads through file APIs. Bound concurrency and reserve bandwidth for sync. Provide English, Russian and Armenian UI labels, status IDs and actionable failures through the shared locale system.

## 6. Migration, deployment and rollback

**Compatibility constraint.** [officebridge_updates.py](../officebridge_updates.py) accepts schemas 1 and 2 and requires schema 2 for server discovery. [upgrade.py](../packaging/server/upgrade.py) checks for 2 after switching data, [manage.py](../packaging/server/manage.py) and [server startup](../server/__main__.py) enforce versions, and [Agent update checks](../agent/updates.py) validate peer metadata. A direct schema 3 release would break normal selection or transition.

1. Prefer an explicitly documented, backwards-compatible schema 2 extension with independently versioned print tables (print schema 1). Keep existing table shapes, API generation 1, compatibility response and file revision semantics. Negotiate print protocol 1 via a separate authenticated capability endpoint. Missing endpoint, incompatible version or old Agent means printing unavailable with sync unaffected. Never mask an incompatible change as schema 2.
2. Install additive tables and indexes under the existing exclusive installation lock in a transactional, idempotent extension migration after the offline backup. Handle fresh installations too. Check free space, foreign keys, integrity, exact extension version and private blob references. Unknown extension versions disable execution safely. Old binaries must be able to open the result and ignore print-only data. Test user/token changes, orphan cleanup and rollback with synthetic jobs. If this fails, require a separately approved signed compatibility bridge before schema 3.
3. Ship Server first with publication and IPPS disabled. Keep the current RSA-3072 verification, signed package checks, administrator upgrade command, one verified offline snapshot including the print directory and previous bundle. Extend backup validation to cover print hashes and incomplete states. Do not introduce environment keys that the previous manager rejects during handover. The updater runs a [trial container](../packaging/server/upgrade.py) against the data. A trial must never issue print permits or dispatch jobs.
4. Update the Agent through its existing signed flow with the previous installer, protected settings, token, IDs and journal preserved. Quiesce claims before any upgrade. Drain or explicitly hold active attempts. Require fresh publication and reconciliation before enabling work. Revalidate WebDAV and sync only at affected interfaces.
5. Rollback closes submissions and dispatch first. Preserve journals, new data and all ambiguous outcomes. A restored snapshot can resurrect already printed jobs. Hold **all restored work** for reconciliation with Agent evidence and operator review, rotate the dispatch epoch and invalidate existing leases before resuming. Never restore stale data over newer writes. A previous server may continue file service only after compatibility is demonstrated.

## 7. Initial local evidence on 24 December 2026

Non-elevated Windows 11 Enterprise LTSC 26100.10248, 64-bit Python 3.12.10. Inline probes used the repository environment and temporary synthetic data. This baseline preceded the isolated environment and virtual print trials in section 9.

| Probe | Result and limit |
|---|---|
| PowerShell Get-Service Spooler, Get-Command Add-Printer, Get-PrinterDriver and aggregate Get-Printer | Spooler running, IppURL parameter available, Microsoft IPP Class Driver present. Seven local and one connected queues enumerated. These are development host counts. No target permission, office device or IPPS enrollment inference. |
| Python standard-library ctypes with OpenPrinterW, DocumentPropertiesW, DeviceCapabilitiesW and CreateICW on Microsoft Print to PDF only | Read-only round trip returned IDOK. DEVMODE required 5,428 bytes including 5,208 private bytes. Paper IDs, dimensions and names each reported 84 entries. Color reported, duplex absent, maximum copies 1. Information context reported 4961 × 7016 at 600 dpi. No StartDoc or settings write. |
| Eight SQLite connections racing a conditional claim in a temporary database | Exactly one update succeeded. After committing intent and reopening, lease-only recovery changed zero rows. This tests the SQL primitive, not end-to-end crash safety. |
| FastAPI TestClient with the current security middleware and a synthetic Get-Printer-Attributes POST | HTTP 403 without the application header, confirming the need for separate ingress. |
| Existing portable Nginx 1.30.9 and temporary FastAPI byte receiver on loopback high ports | Both TLS hops verified with temporary certificates. Fixed-length and chunked 128-byte binary requests arrived unchanged and returned the expected HTTP 200 application/ipp bytes. The first launch failed on a short Windows temp path and succeeded with the resolved full path. This was transport only, without an IPP engine, Windows printer setup, actual port 443 or document submission. |
| Python import inspection and public PyPI metadata | No pywin32, pypdfium2, pyipp or ippserver in the project environment. Candidate wheels exist. No native renderer, physical output, driver fidelity or installer experiment was performed. |

## 8. Minimum remaining work and acceptance

Each gate uses synthetic documents first. Obtain separate authorization for software installation, printer provisioning, network changes, physical tests and deployment. Keep the original file pilot intact.

| Order | Experiment and acceptance decision |
|---|---|
| Before v0.2 implementation | Use an approved isolated, trusted HTTPS endpoint on 443 with a reference IPP component and a discard sink. No production proxy changes. Direct Windows 11 to two paths on one hostname. Defer Windows 10. Record exact build, standard-user versus IT enrollment, class driver selection, challenge/replay and cross-user isolation. Test PDF-only then a reference raster/color profile. Observe actual operations, PDL, ticket, retry identity and spooler status with one synthetic page. Stop if a new client, unsafe credentials or policy bypass is necessary. Record unsupported builds explicitly. |
| v0.2 foundation | Implement version negotiation, additive migration, publication, active-user and owner checks, private payloads, immutable tickets, queue and journal first. Use a fake spooler to exercise two contenders, duplicate submission, cancellation, revocation, tampering, disk limit, disconnect before and after StartDoc, lost acknowledgement and backup restoration. Require no automatic second submission after intent. |
| v0.2 renderer and Web | Add Agent selection, renderer, Web Printers/Print jobs screens and printing from Files. Submit both sources. Modify and purge the shared original after acceptance and verify the sealed bytes. Exercise all limit boundaries and competing reservations. After dependency approval use a controlled virtual output queue with fixed private output. Measure peak memory and compare a two-page multilingual PDF with fine text, image, margins and rotation. Reject malformed or excessive inputs. Verify a stalled driver leaves sync responsive and a missing folder leaves printing available. Test the old/new component matrix and signed upgrade/rollback on disposable data. |
| v0.2 practical acceptance | With approval, publish exactly the two selected queues. Print a small marked PDF on each from Web. Verify destination, paper, orientation, color/mono, supported duplex binding and copies with the smallest combined set. Check active and disabled accounts, owner and administrator visibility, offline recovery, status and no duplicates. Compare actual sheets. No physical fault injection. |
| v0.2.1 conditional implementation | Integrate the selected codec, authenticated IPPS routes, truthful capabilities, supported PDL adapters and status mapping. Verify binary framing and limits with ipptool and the native client. Check wrong URI, unauthorized job access, cancellation, lost response and repeated Send-Document against a sink. No new queue or second Agent. |
| v0.2.1 practical acceptance | On each supported target build add both printers with the approved permissions. Print from a simple editor and an Office application via the standard dialog without browser, manual conversion, VPN or extra client. Confirm independent routing, settings, output and isolation after sign-in changes. Prove no duplicate after reconnect. Document any IT provisioning requirement. Keep IPPS off if any security or interoperability gate fails. |

## 9. Combined Windows 11 lab

**24 December 2026.** This is a local feasibility experiment. The synthetic sink and the virtual driver are separate parts of one lab. No result below demonstrates end-to-end native Windows IPPS printing.

### Location and repeatability

The private directory `%LOCALAPPDATA%\OfficeBridge-Print-Lab` is outside the repository, deployed components and their data. It contains a separate Python 3.12 x64 venv, pinned wheels, local scripts, a short-lived localhost certificate and private key, the synthetic PDF and two virtual outputs. Never publish this directory. No machine certificate was imported. No production service or physical printer was contacted. The listener binds 127.0.0.1:443 only during a run. No Windows service, driver, system policy or persistent printer was installed or changed.

- **Existing results need no rerun.** For a future approved repeat, run `Start-Lab.cmd` as a standard user. It calls sample.py, sink.py with trials.py, and render.py at both resolutions, including the dedicated virtual queue. Do not select a different output device. The individual steps were exercised directly. The convenience launcher was syntax-checked only.
- **Manual IPPS session.** Use `Start-Lab.cmd --interactive` in a normal desktop session. A masked prompt sets a disposable ASCII secret for the synthetic account. Do not reuse real credentials. The process expires after 15 minutes or stops with Ctrl+C. It never forwards jobs. The launcher renews the temporary file certificate when necessary using the existing Git for Windows OpenSSL. It does not configure Windows trust.
- **Native discovery** is separate from the launcher. The initial discovery.py probe supplied no credentials and served only a challenge. No automated elevation, driver installation or persistent queue setup is included in the normal run. Do not run lab code elevated. Only a separate, authorized provisioning step may need elevation.

### Package review

Downloaded only from PyPI project metadata and files.pythonhosted.org over HTTPS. Matched upstream project links and release SHA-256, examined archives and notices before use. Installed the two binary wheels with isolated pip, local wheels, no index, no dependencies and mandatory hashes. The dependency check passed. All first-party lab scripts carry the project header. No release artifacts were built.

| Artifact | SHA-256 | Scope |
|---|---|---|
| pywin32 312 cp312 win_amd64 | `b457f6d628a47e8a7346ce22acb7e1a46a4a78b52e1d17e1af56871bd19a93bc` | [Upstream](https://github.com/mhammond/pywin32) Win32 notices retained. The wheel also contains unrelated components including LGPL adodbapi. Exclude unused modules before distribution. |
| pypdfium2 5.16.0 win_amd64 | `20b6c37a2e88c2f8a446f4c64fa782fb55851202026bff743583be7ea7be47dc` | PDFium 161.0.8216.0. Binding, engine and third-party notices retained in the venv. |
| ippserver 0.2 py3 | `e861e39fd65645384f243b4bd5a791dba61a6238ad318527e0b7d66de71619ed` | Only the message codec is imported from the verified wheel. The [BSD-2-Clause license](https://github.com/h2g2bob/ipp-server/blob/master/LICENSE) was retrieved separately because the wheel lacks the file. No external printer backend or requests dependency is used. |

### IPPS results and the remaining gate

The two logical printers are `ipps://127.0.0.1:443/ipp/printers/alpha` and `ipps://127.0.0.1:443/ipp/printers/beta`. The test client verified the file certificate and host, used a synthetic Basic credential inside TLS and checked binary request IDs and results. An unauthenticated request received 401. Advertised PDF, PWG Raster and JPEG are experimental sink options only. Bodies are discarded after signature classification and hashing. The lab uses a bounded in-memory body, a small job dictionary and limited job queries. It is unsuitable for public traffic. The library serializer hardcodes IPP 1.1, so the lab replies with the requested version explicitly. This prototype does not establish profile compliance.

| Experiment | Observation |
|---|---|
| Synthetic IPP | Separate discovery URIs, mismatched queue rejection, Validate-Job, unsupported MIME and excessive copies rejection passed. Alpha accepted Print-Job with a fixed length. Beta accepted Create-Job followed by chunked Send-Document. Both received identical 119,940-byte PDF content, verified by digest. |
| Job settings and state | Verified media, orientation, two copies, color, long-edge duplex and 600 dpi attributes in memory. Observed pending-held, completed at the sink and canceled states. Get-Jobs, Get-Job-Attributes, wrong-queue lookup and cancellation were checked. No physical setting was exercised. |
| Windows 11 Enterprise LTSC 26100.10248 | The Microsoft IPP Class Driver v4 is present. Non-elevated `Add-Printer -IppURL https://127.0.0.1:443/ipp/printers/alpha` returned `0x80070005` (access denied). Zero native IPP POSTs reached the challenge receiver. Queue inventory was unchanged. This establishes a local provisioning barrier, without identifying the exact permission or policy. |
| Unresolved at the first checkpoint | Native credentials, trust, queue installation, PDL, ticket and polling were still unknown. The PDF in this initial check came from Python. See section 10 for the subsequent Windows results. |

**Trust requirement.** No usable localhost identity was found in the inspected personal certificate stores. The inspected machine IPP policy key was absent. [Microsoft documents that the unconfigured IPP TLS policy can ignore certificate errors](https://learn.microsoft.com/en-us/windows/client-management/mdm/policy-csp-printers#configureipptlscertificatepolicy). A connection alone does not prove server verification. Never disable verification or send real credentials for this trial. Require a trusted test identity and evidence that invalid certificates are rejected before relying on native authentication.

**Follow-up.** The initial permission barrier and the native trial are documented in [section 10](#10-native-windows-11-ipps-trial). The initial HTTP 403 test concerned the existing application middleware. The isolated native receiver used HTTP 401 for a Basic challenge.

### PDF and Windows spooler results

The generated sample contains three A4-like pages in portrait, landscape and portrait order, 6-point text, fine strokes, color patches and an embedded synthetic RGB gradient. The harness used 256-row PDFium bands, pywin32 queue and spool job queries, and documented Win32 calls for per-job DEVMODE, GDI StartDoc, ResetDC, StretchDIBits, StartPage, EndPage and EndDoc. It checked the exact local Microsoft Print to PDF queue, driver, port, processor and idle state and supplied a unique private PDF output path. No default printer or global driver preferences changed.

| Input raster scale | Render only | Render with virtual driver through EndDoc | Virtual output |
|---|---|---|---|
| 300 dpi | 0.117 s, 39.20 MiB | 2.581 s, 197.32 MiB | 849,875 bytes |
| 600 dpi | 0.373 s, 46.02 MiB | 5.055 s, 566.35 MiB | 1,998,455 bytes |

Each cell is one fresh Python process. Memory is the process peak working set sampled before output inspection, excluding separate spooler processes. Timings are local observations, not capacity guarantees. The dpi values describe the source raster. The virtual driver used its own device resolution.

StartDoc returned a positive ID observed through GetJob. Both outputs reopened in PDFium with three pages, correct orientation order and red and blue marker positions. Thumbnail regions contained text and line detail and at least 255 distinct gradient channel levels. Band hashes matched between standalone rendering and the respective virtual run. A pixel indexing error in the original checker was corrected and the existing 300 dpi output rechecked without printing it again. Fine-detail fidelity, duplex, paper handling and color accuracy on the office lasers remain open.

**Resource decision.** Keep one active print worker per Agent initially. Begin office qualification at 300 dpi. At 600 dpi the combined process approached 566 MiB despite banding. A renderer-only limit cannot bound driver memory. Check whole-worker and spool disk headroom, apply separate time and memory limits and offer 600 dpi only after representative measurements. Never silently replace a requested resolution. The synthetic lab did not test hostile PDFs, production isolation, 500-page jobs or sustained loads.

**Review status.** The author accepted the PDFium/pywin32 results within laboratory scope. Retain both raster scales subject to qualification on physical printers. The native follow-up below supersedes the earlier open questions where indicated.

## 10. Native Windows 11 IPPS trial

**24 December 2026 · decision.** Windows delivered four synthetic jobs to the two virtual queues through the installed Microsoft IPP Class Driver v4. One administrative setup per queue was sufficient. Daily submission ran without elevation. **Do not deploy native IPPS with the observed certificate behavior.** Successful Basic authentication does not protect a user when the client fails to verify the server. No product implementation is authorized by this result.

### Provisioning and authentication boundary

- Same Windows 11 Enterprise LTSC 26100.10248 host and loopback lab as section 9. Only a narrowly scoped PowerShell provisioning and cleanup helper ran under UAC. The receiver, temporary credential UI and print application ran under the ordinary desktop token. No driver installation, policy edits, physical printing, live deployment or additional PDF renderer trials took place.
- The initial ordinary-user Add-Printer attempt failed with 0x80070005 before any POST. With elevation, directed discovery reached the receiver over TLS 1.3. This isolates the first failure to the local provisioning privilege boundary on this PC. It does not identify a specific GPO or establish a universal requirement.
- With a Basic challenge on discovery, Alpha sent three unauthenticated POSTs, received three HTTP 401 responses and returned 0x80070BC4 (no printers found). No usable queue was created by this attempt. Allowing only Get-Printer-Attributes without credentials enabled both installations on the same host and port. Job operations still required Basic. Distinct resource paths and printer UUIDs produced separate unshared queues, each with a different temporary WSD port. The IPP requests reached the correct paths.
- The tested directed discovery URLs were `https://127.0.0.1:443/ipp/printers/alpha` and `https://127.0.0.1:443/ipp/printers/beta`. The receiver returned corresponding IPPS printer URIs. The class driver was already present. Windows reported both queues ready. Avoid exposing device addresses, job data, office identities or confidential queue names through public discovery. A product manager must explicitly accept any residual metadata disclosure.
- Before entering any temporary credentials, the helper added only the fingerprint-checked self-signed loopback leaf to LocalMachine Root for the spooler. No private key was imported. Windows trust verification then passed. A separate Python client required explicit trust in the lab certificate file. No certificate checks were disabled.

### Observed job flow

Two independent standard Windows Forms PrintDialog calls selected the matching lab queues. A local guard checked the queue, installed driver, expected port and print-to-file flag before dispatch. The documents contained a synthetic label and a blue rectangle drawn with GDI. No source PDF, browser, manual conversion or installed OfficeBridge client was involved. The previous virtual PDF output test was not repeated.

| Observation | Alpha | Beta |
|---|---|---|
| Dialog and effective ticket | A4 portrait, color, simplex, 1 copy | A4 landscape, monochrome, long-edge duplex, 2 copies |
| Driver request | 300 × 300 dpi, quality 4 | 300 × 300 dpi, quality 4 |
| Send-Document | application/pdf, PDF header, 56,362 bytes | application/pdf, PDF header, 56,628 bytes |
| Receiver job IDs, initial and repeat | 2 and 3 | 1 and 4 |

For each submission the authenticated sequence was Validate-Job → Create-Job → Send-Document with last-document true → Get-Job-Attributes. Each operation succeeded. Windows showed Printing/Retained while awaiting credentials. The sink marked the document completed after receipt, and both local queues drained. The receiver discarded all document bytes. These observations establish transport, routing and driver-side rendering for this advertised set and application. They do not prove physical completion, universal PDF output or native 600 dpi.

**Credentials.** HTTP 401 at job submission opened the Windows credential prompt on each queue. The author entered a disposable lab identity. The receiver verified the Basic value without logging it. Credential Manager had distinct generic IPP targets matching the two printer UUIDs. A second non-elevated process for each queue submitted the same settings. After the challenge Windows reused the stored credential with no new prompt and both jobs completed. This confirms reuse within one Windows sign-in only. Reboot persistence, revocation after caching and behavior under another Windows account remain open.

**Isolation.** With explicit leaf trust, anonymous and unknown credentials were rejected with HTTP 401 for job status, enumeration and cancellation on both paths. A separate ephemeral loopback test used two authenticated synthetic principals with the same claimed requesting-user-name. Each saw its own reservation. Cross-owner status, Send-Document and cancellation were refused, and each owner could cancel its own reservation. This checks the small lab ownership filter independently. The native run used one Windows profile and one synthetic account. A second Windows profile must still demonstrate that no credentials or job access cross profiles. No OS account was created.

### Invalid TLS certificate and release gate (original trial before strict policy)

The native discovery client reached the application before Windows trusted the original certificate. After positive tests, the two stored lab credentials were removed and the receiver was replaced with a fresh untrusted certificate whose DNS name did not match the loopback address. A Windows Schannel control request failed with SEC_E_UNTRUSTED_ROOT. During a negative Alpha submission the IPP client nevertheless sent four TLS 1.3 POSTs without Authorization to the invalid endpoint. The receiver refused every request with HTTP 403. The queue reported an error and the synthetic job was canceled. The error came from the receiver, **not** from client certificate rejection. The test did not disclose credentials or accept a document.

This matches the [Microsoft IPP TLS policy documentation](https://learn.microsoft.com/en-us/windows/client-management/mdm/policy-csp-printers#configureipptlscertificatepolicy) for unconfigured certificate checks. The machine IPP policy key was absent. The combined negative case cannot distinguish each certificate error independently. A public certificate on the legitimate server alone cannot force clients to verify it.

1. For a future approved Windows pilot require IT to enforce full certificate checks using ConfigureIppTlsCertificatePolicy with no ignored errors, and require IPPS transport where supported. Verify the effective configuration. No policy was changed during this trial.
2. Before entering real credentials, require rejection of untrusted, wrong-name and expired certificates **before any HTTP request** and positive discovery with a valid chain. Verify authentication, logout/revocation and separation under two real Windows accounts. Use only synthetic documents for these tests.
3. If client policy or isolation cannot be guaranteed, retain authenticated Web PDF on that PC and leave native IPPS disabled. The observed authentication sequence does not justify a separate login service or new client. Keep one format-independent queue. Prefer PDF for this driver profile. Test PDF-only advertisement before advertising production capabilities. Do not promise acceptance of other formats until corresponding decoders have been qualified.

### Cleanup and retained lab

The helper removed both temporary queues and their ports, then removed the exact temporary trust entry. Both matching Credential Manager records were deleted. Final checks counted the original eight queues and fifteen ports, zero lab queues or ports, no matching Windows root trust or saved credentials, no elevated helper and no listener on 443. The negative certificate and its private key were removed. The isolated scripts and original local test material remain outside the repository. No production service or system security policy was changed.

## 11. Strict Windows 11 IPPS follow-up

**Decision on 24 December 2026.** The author accepted the native feasibility and PDF lab findings within the observed scope. This section supersedes the pending checks in sections 9–10. Product IPPS remains disabled. There is no IPP route, credential issuer or native queue installer in v0.2.

On the same Windows 11 LTSC build 26100.10248 the author approved temporary strict certificate checking and a disposable second local profile. The [Microsoft policy description](https://learn.microsoft.com/en-us/windows/client-management/mdm/policy-csp-printers#configureipptlscertificatepolicy) and the installed Printing.admx and Printing.adml were used together. The original IPP policy key was absent. Only ConfigureIppTlsCertificatePolicy was changed. SecurityFlagsBlockUnknownCA, SecurityFlagsBlockCertWrongUsage, SecurityFlagsBlockCertCNInvalid and SecurityFlagsBlockCertDateInvalid were each set to DWORD 1 under `HKLM\Software\Policies\Microsoft\Windows NT\Printers\IPP`. No other policy was modified. Do not infer this protection from HTTPS alone.

An elevated helper handled provisioning and cleanup. The disposable loopback HTTPS sink ran without elevation with a single Alpha queue using the Microsoft IPP Class Driver. The previous dual-path result stands. The temporary issuer had no persisted signing key. The only anonymous IPP operation was minimal published printer discovery. All job operations required authentication.

| Leaf presented | Native client observation |
|---|---|
| Trusted, current and matching | TLS 1.3, usable discovery, authentication challenge and successful submission. A separate Schannel curl control reported CRYPT_E_NO_REVOCATION_CHECK because the lab issuer provided no CRL. The native result does not qualify revocation checking for a production CA. |
| Untrusted issuer | 11 connection attempts, zero HTTP requests |
| Trusted issuer, wrong name | One connection attempt, zero HTTP requests |
| Trusted issuer, expired | 19 connection attempts, zero HTTP requests |

Counts include polling and retries, not independent samples. Windows displayed print errors during the negative checks. They do not prove which specific retry caused a notification. A pending job continued when the valid certificate returned. Do not rely on a TLS failure to remove pending jobs.

With only application/pdf advertised, a standard-user job reached the sink as PDF (MIME and header checked, 56,362 bytes). The sink reported completion. After HTTP 401 Windows prompted for a disposable credential and saved it. The original profile retained the matching record. A subsequent job automatically reused authentication after a challenge. The laboratory server simulated revocation, rejected it with HTTP 403 and accepted no new job. No physical device was involved.

A separate ordinary Windows profile was loaded and a process under its distinct SID saw no matching Alpha printer UUID in Credential Manager. Its attempted submission exited with code 1 before any HTTP request. This proves separation of the observed stored entry only. Independent account attribution and denial of cross-profile use through the spooler remain **unverified**. A future approved trial needs successful distinct jobs from two interactive sessions and denial after individual revocation. Require dedicated revocable print credentials bound to active OfficeBridge accounts, no reuse of Web or Agent secrets, strict TLS and minimal anonymous technical discovery only. Keep PDF as the only accepted print format until evidence justifies another decoder.

Cleanup restored the absent policy key and removed the temporary account and profile, lab credential, queue, port, issuer trust, temporary leaf keys and listener. The original eight queues and fifteen ports remained. The external lab was retained. No production endpoint, Agent installation or physical printer was changed.

## 12. Local v0.2 implementation and operator contract

**Source candidate 0.2.0 RC1 at the time of local testing.** See [section 13](#13-preparation-for-manual-rc1-acceptance-24-december-2026) for the subsequent AppContainer qualification, driver containment and manual acceptance instructions. Sections 2–8 describe the design and acceptance targets. The following records the implemented subset and its boundaries. No new service, separate office Agent or IPPS ingress is required.

- [Server queue](../server/printing.py) adds print_meta, print_printers and print_jobs in one transaction on startup under the existing installation lock. SQLite user_version stays 2, the print extension and protocol are 1, and /api/compatibility keeps the API generation 1 response. Unknown print versions reject print operations. The existing user table, sessions, revocable Agent bearer, audit log and file revision remain authoritative. Worker routes explicitly require the bearer. Users can inspect and cancel their own jobs. Administrators manage all jobs and limits. Active users share the published devices.
- The [Agent](../agent/printing.py) starts an independent outbound worker only after local selection. Save the connection first. In Printers select installed office queues, verify the names and confirm. Clearing selection withdraws publication on the next successful contact and cancels pending work. Replacing a queue or driver requires explicit local review. A failed probe hides that device and holds its pending jobs while other healthy devices remain available. Manually exclude virtual devices and redirected queues. Name and port filters cannot identify every third-party virtual driver. The trusted local operator controls the allowlist. Up to 32 bindings, each pinned to a random ID and a local fingerprint, are stored in the user's protected profile. Changing server origin requires reconfiguration. The print loop never scans the shared folder and has its own authentication, retry delay and shutdown signal. A paused sync loop leaves printing active. Exit Agent to stop both.
- [Web](../web/app.js) uses GET /api/print for publications, contact age, queue, limits and protocol. Jobs refresh every five seconds. The view prioritizes active jobs and returns up to 501 rows. Settings exposes all eight limits listed in section 5, with validated upper bounds. The proxy may impose a lower effective upload limit. Printers submits a raw PDF. Files sends the selected entry ID and SHA-256 without a browser round trip for the body. The server verifies the active object before and after the private copy. A stale selection fails. Neither path writes a shared file. Select media, orientation, color, sides, copies and DPI from reported choices. Reusing the same user submission key with different bytes, target or settings fails.
- Bodies use random immutable names under the private print directory, outside the file API, trash and WebDAV. Access relies on service-directory permissions, not application-level encryption at rest. Four concurrent reservations at most, a separate quota and a 64 MiB free-space floor bound staging. Size, PDF prefix and digest are checked before sealing. Final parsing, page and impression checks precede authorization to spool. No shell, browser PDF viewer, Office automation or client-supplied device address is used. Final bodies are removed during cleanup. History defaults to 30 days. Unresolved outcomes and local deduplication evidence survive automatic history pruning. Backups and Windows spool retention are independent.
- Publication and claim use one active executor, FIFO within a printer and preference for a different printer on the next claim. Download leases last 180 seconds and are renewed during long transfers. The permit compares the current capability snapshot, ticket, active owner, attempt and limits. Dispatch cannot be leased again. Its 900-second deadline yields unknown. An interrupted pre-permit transfer can be reclaimed after expiry. Before requesting permission the Agent commits a unique intent to a local SQLite ledger. It records the returned spool ID, checks available Windows status against the binding and document label and retries an idempotent terminal acknowledgement. After an interrupted intent it conservatively reports unknown. There is one final acknowledgement per attempt, no sequence of progress events to reorder. A server rewind cannot make an existing local intent print twice.
- Cancel before dispatch is definitive. During dispatch the server marks the outcome unknown and the Agent checks for cancellation between pages, calling AbortDoc on the open document when possible. Windows may already have emitted pages. An accepted EndDoc means submitted to Windows, never confirmed paper delivery. There is no automatic resubmission or cancellation after handoff. Inspect the office device and journal before explicitly submitting new work.
- [Windows adapter](../agent/winprint.py) uses pywin32 for installed queue information, status and capabilities. Native DocumentPropertiesW validates a private DEVMODE including driver-specific bytes. The isolated driver process creates a printer DC only for the selected binding, checks actual DPI and fits each page inside the printable area. A4, A3, A5, Letter and Legal are filtered by driver support. Copies are delegated once to the driver. Portrait or landscape is chosen per job. Color accuracy, duplex edges, margins and actual copies require device qualification.
- [PDF worker](../agent/pdf_worker.py) uses the vetted libraries from section 9. The initial implementation used a separate single-use child that lowers process integrity, applies a restricted thread token, receives no Agent credential arguments and exchanges document bytes and bounded BGRx bands through pipes. A Windows Job Object imposes 768 MiB per process, a process-count limit and termination on close. A 600-second watchdog covers the decoder process tree. Reject encrypted input, dimensions above 16,000 pixels, more than 80 million pixels per page or 20 billion per document. Render 256 rows at a time. This is resource containment. No AppContainer or explicit network-deny policy was installed. Do not assume complete protection against native engine compromise. Review isolation before accepting untrusted production PDFs. The watchdog does not terminate a blocked vendor driver in the Agent.
- [Signed maintenance](../packaging/server/README.md#web-pdf-operations) retains the existing RSA verification flow. The updated trial launcher disables print operations. Keep clients blocked throughout an upgrade including a transition from a previous manager. Offline verification checks active blobs. A verified backup with active work adds a manifest-covered print-restore marker to the copy only. Its consumption invalidates attempts and holds restored jobs as unknown. Preserve it and the current Agent ledger. Never overwrite later writes with old data. The Agent updater waits for print shutdown and includes selections and journals in its profile copy. The build recipe pins the reviewed wheels, collects engine data and notices and excludes unused adodbapi. Inspect the actual packaged binaries, license files and subprocess behavior before release.

### Local verification on 24 December 2026

The targeted runs covered **13 new printing tests and 20 related regression cases** (distinct pytest cases, excluding reruns). One old signed-bundle test initially expected the previous manager tag. Updating its synthetic release to match the source version restored the positive case and all five tampering cases passed. No signing or build was performed.

- Run `python -B -m pytest -p no:cacheprovider -q tests/test_printing.py` with the project test dependencies. On Windows the isolated lab interpreter also had the reviewed pywin32 and pypdfium2 wheels and used the repository test dependencies. OB_TEST_PDF pointed only to the synthetic multipage sample. Without that optional variable the normal suite substitutes a decoder and skips the lab-only bounds test. The Agent-to-server test ran with actual decoding at 300 dpi and a recording spool substitute. The bounded decoder also streamed the sample at 600 dpi, rejected malformed bytes and enforced page limits. A read-only native driver check returned a validated 5,428-byte private A4 600 dpi DEVMODE on Microsoft Print to PDF. No StartDoc or physical output was requested in these product checks.
- Verified role isolation, revocation, per-Agent authorization, cancellation, stale snapshots, source replacement, integrity failures, concurrent reservation and claim, byte quota, settings changes, copy and impression limits, expiry, expired leases, dispatch timeout, idempotent acknowledgement, crash evidence, replay prevention, independent publication with no sync folder, paused devices, trial refusal, unsupported print schema, verified backup and restore hold. Edge exercised both PDF sources, settings, job monitoring, cancellation and three languages over a certificate-verified local relay.
- Related pytest selections in test_agent, test_server_package, test_webdav, test_updates and test_locales covered wrong TLS and token revocation, compatibility, restart and backup, file revisions across clients, update authorization and handoff, installer bundle checks, upgrade sequencing, opt-in checks, Agent and Web dialogs, localization and audit. Starlette issued a test-only deprecation warning about its httpx TestClient adapter. The language checker `python -B officebridge_i18n.py --check` passed with 360 keys per language. `node --check web/app.js`, in-memory Python compilation and `git diff --check` passed.
- A separate disposable source compatibility check used Server 7adee0f and Agent 0d98e35 from local Git history. With the same synthetic schema 2 directory the sequence 0.1.3 → 0.2.0 → 0.1.3 → 0.2.0 preserved an outstanding job and both test files. Old and new synchronization code could operate across the transition. This was an in-place binary-version rehearsal on test data. Restoring an older backup is a different operation and the verified backup test held outstanding work as unknown.
- **Remaining at the initial review, updated in section 13** — review the packaged decoder and licenses, isolation of untrusted input, signed Ubuntu upgrade and rollback, firewall/proxy limits and Windows installation. With separate authorization qualify both office devices, output quality at each supported resolution, color, media, copies, duplex, driver stalls, interruption and paper-level reconciliation. Verify strict per-profile native identity before considering v0.2.1. No physical job, production change, release, commit or push was part of this task.

## 13. Preparation for manual RC1 acceptance, 24 December 2026

The architect accepted section 12 within its local scope. Strict TLS and PDF-only IPPS evidence stand. The remaining cross-profile identity check belongs to v0.2.1. No product IPPS was added. This section supersedes the earlier process-isolation and driver-watchdog limitations for **source runs**.

### Windows decoder boundary

[The launcher](../agent/pdf_sandbox.py) creates a fresh [Windows AppContainer profile](https://learn.microsoft.com/en-us/windows/win32/api/userenv/nf-userenv-createappcontainerprofile) per document, with a unique SID and **zero capabilities**. The first attempt using a derived SID alone failed before receiving document data. The working launcher provisions and removes the container profile without creating another Windows account or changing machine policy. It stages the runtime in a separate temporary directory, grants only that SID read and execute access there and leaves the Agent directory ACLs unchanged. The source path stages the interpreter, standard library and PDF dependencies. The frozen path stages the executable and bundled runtime and needs a packaged smoke test.

The [extended startup attributes](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-updateprocthreadattribute) carry the security capabilities and an explicit pair of pipe handles. Only Windows directory and user profile location variables are passed. Document input uses an anonymous pipe. The child has no Agent token, client, original file handle or printer handle. It starts suspended. The parent attaches a kill-on-close Job Object before resuming it. The decoder checks TokenIsAppContainer before reading input. Failure to create the boundary fails the job without a less restricted fallback.

- The job permits one process, 768 MiB committed process memory, a [40 percent CPU hard cap](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-jobobject_cpu_rate_control_information) and 600 seconds wall time. Windows accepted the rate control. Sustained CPU utilization was not benchmarked. Pixel, page and band bounds remain in force.
- [Isolation canaries](../tests/test_print_isolation.py) ran under the same token and launch path. Reading and overwriting a synthetic settings file, creating a sibling, writing into the staged runtime and opening the parent for memory reads all failed. The original bytes remained intact. The test did not inspect real credentials. An 800 MiB allocation failed. A second process was refused with Windows error 1816. A deliberately stalled test decoder was terminated with a shortened watchdog.
- An outbound TCP connect to the documentation address 192.0.2.1 returned WSAEACCES (10013). A loopback listener first accepted a normal control connection. The container connection timed out with 10035 and the listener accepted nothing from it. These observations apply to the tested Windows 11 configuration. [AppContainer isolation](https://learn.microsoft.com/en-us/windows/win32/secauthz/appcontainer-isolation) still permits access to explicitly granted resources, the container's own storage and some OS files. No system firewall rules or loopback exemptions were added.
- Both 300 and 600 dpi were checked again because the process boundary changed. The new child decoded the multipage sample and rejected the malformed and over-limit samples. Cleanup checks found no remaining lab session, decoder staging directory or matching temporary package profile. Abrupt termination of the parent can leave temporary directories or a profile for operator review.

### Driver hangs and replay

[Win32 printer calls](../agent/winprint.py) now run in spawned processes. Enumeration, capability queries, status and GDI work have a 60-second inactivity deadline for driver responses. Only the Agent owns the HTTPS client and durable execution ledger. The driver requests permission, reports the spool ID and receives bounded pixel bands. The parent validates message order and sizes. A hung process is terminated independently of the sync worker. The deadline covers missing driver replies. PDF rendering and HTTPS calls have their own time limits. It does not repair a hung Windows spooler or revoke pages already accepted by a device.

A synthetic child requested permission, recorded ID 71 and stopped responding. With a three-second test deadline, file synchronization delivered an independent file during the stall. The final state was unknown locally and on the server, the acknowledgement survived reopening the ledger and no job could be reclaimed. A separate disposable driver substitute verified normal permit, spool ID, cancellation query and exact band transfer. No real StartDoc call was made. Before permission, a driver failure can safely be reported as failed. After permission, check the device before creating a new submission.

### Disposable Windows acceptance lab

Run **%LOCALAPPDATA%\OfficeBridge-Print-Lab\Start-RC1.cmd** as the normal developer user. The launcher and acceptance.py are local lab assets outside the repository. They reuse the vetted lab interpreter and repository dependencies. Each run creates a private temporary server database, certificate, DPAPI-protected Agent profile and COMMON directory. The server binds a random IPv4 loopback port. A Playwright route relays Edge requests only to the local origin through a certificate-verifying HTTPS client. It blocks external requests and release checks. No system certificate installation, browser TLS exception, startup registration or production configuration is required. Keep the launcher console open. Do not copy real data into the lab.

1. Edge opens independent signed-in admin and reader sessions with temporary random credentials. The Agent's accounts button displays them locally if needed. The connection and synchronization paths are fixed for the session. Use the Agent buttons PDF and COMMON to open the samples and local share.
2. In Printers choose LAB Alpha, select Single page.pdf from the PDF folder and inspect paper, orientation, color, sides, copies and DPI. Submit and follow Print jobs. Both LAB devices discard rendered bands. For these virtual devices the Windows handoff status is simulated. No Windows printer queue is installed.
3. In Files select Print PDF beside Shared sample.pdf, choose LAB Beta and cancel during the eight-second preparation interval. Submit again to observe completion. Check visibility between the two Web accounts. Test the editable limits as administrator.
4. While a job is preparing, create a small text file in COMMON. Refresh Files after the next synchronization cycle. Pause synchronization in Agent and submit to a LAB device. Resume synchronization and verify any pending file change.
5. Optional paper test only at the author's request. In Agent open Printers, explicitly select an available office printer and save. No physical device is selected initially. Two local WSD queues returned 300 and 600 dpi respectively. Both validated a private A4 portrait monochrome simplex DEVMODE in memory. Device readiness and paper output remain unconfirmed. Select the intended device in Web, one page, A4, one copy, then check the local confirmation dialog. Every physical job requires a separate affirmative decision using the visible 120-second countdown. The original 60-second prompt was replaced after manual acceptance. Refusal or timeout causes no handoff. This extra prompt belongs only to the lab.
6. Close the Agent normally to close the test browser and server and remove the disposable profile, share and database. The sample folder and launcher remain for future sessions.

The headless acceptance.py --check path excluded physical targets. It verified two Web sessions, the synchronized sample, PDF upload through the virtual sink, the submitted status, submission from Files to the second device, cancellation and user visibility. In the first smoke test a Playwright evaluation helper conflicted with the existing CSP. The test now waits for rendered controls. No CSP change was made.

### Build and signed update readiness

Nine targeted pytest cases passed across the isolated Windows lab and repository interpreters. They covered test_print_isolation.py, test_printing.py (decoder bounds, executor, driver hang) and test_updates.py (both RC discovery cases and Agent handoff). The lab run used OB_TEST_PDF pointing to the existing sample. The source checks used python -B -m pytest -p no:cacheprovider with those selections. PowerShell syntax and git diff --check passed.

The Windows build prerequisites matched the pinned compiler hash, CPython 3.12.10 x64, Tcl/Tk 8.6.15 and OpenSSL 3.0.16. Both reviewed PDF and Win32 wheel hashes match the build lock. Server payload selection includes printing.py. The release metadata, Compose and manager agree on 0.2.0 RC1, API 1 and Schema 2. Existing local Agent 0.1.2 RC1 and Server 0.1.3 RC1 rollback manifests and package hashes passed the production RSA-3072 verification path. An isolated mock feed offered the new components only with RC enabled. The simulated Agent handoff preserved printer mappings and the journal alongside sync state. No new artifacts were signed.

Use a clean checkout of the subsequently approved commit for release. The current workspace retains the previous dist/OfficeBridgeAgent payload and build.ps1 correctly refuses to overwrite it. Leave that output intact. Before any release, qualify the actual frozen AppContainer launch, multiprocessing entry point, bundled licenses, signed installer and container upgrade/rollback. This task did not build installers or images, access the VPS, update installed components, submit physical jobs, commit, push or publish.

### Manual RC1 acceptance and confirmation timeout

The author verified lab startup, both virtual publications, PDF upload and submission from Files, settings and status display, cancellation, administrator visibility and publication of the physical ECOSYS M8124cidn. Physical output was pending at this point. This investigation did not submit any job to a physical device.

**Evidence from the running session.** Job `484301ff` was submitted at 15:00:31 local time. The server's original three-minute lease deadline of 15:03:32 places the claim at 15:00:32. The terminal state at 15:01:33 was failed with reason device. There was no cancellation, dispatch event, Agent intent or spool ID. The print permission boundary was never crossed. The session data was read through read-only SQLite connections. The local lab directory retains sanitized diagnostic-484301ff JSON extracts outside the disposable session. They contain timings, a shortened reference, ticket, control results and test observations. No PDF, full job identity, token or account data was copied.

**Cause.** The author recalled answering after about a minute or more. The original lab used a blocking Windows confirmation box on the GUI thread with a separate 60-second Future timeout on the worker. On timeout, the worker cancelled the future and classified the resulting exception as a device error. The visible box remained open, so a later Yes had no effect. Replaying the original callback with a synthetic Yes at 61 seconds reproduced a timeout at 60.0 seconds and zero driver calls. This fits the recorded 61 seconds from claim to failure including PDF preparation. The original build did not timestamp the click. No evidence indicates that this job reached StartDoc. The separate offline indication at 15:02:16 cannot be attributed from the old generic exception handler. Later Agent contact was current and there was no active work.

**Driver check.** The selected Windows queue uses Microsoft IPP Class Driver. Its local binding matched. A private 56,016-byte DEVMODE round-tripped A4, portrait, one copy, color, simplex and 600 × 600 dpi. Both the direct check and the isolated child reached a valid printer DC with 4,961 × 7,016 printable pixels. The child ran only the shared device-context preparation path and released the DC. The GDI job sequence was exercised exclusively against a recording substitute. No system defaults, queue settings or drivers changed.

**Correction and diagnostics.** The local acceptance launcher now uses a nonblocking, default-cancel dialog. It displays the remaining time, closes automatically and validates the monotonic deadline again on click. An expired or rejected decision never reaches the driver. This gate is specific to the lab. The Agent's local log now distinguishes driver stages, timeouts, permission, PDF, transport, HTTP and journal errors. The isolated child transmits fixed phase names and numeric Windows errors when available. The lab records only local time, eight-character reference, phase and code in `rc1-print-diagnostics.jsonl` outside the temporary directory. Raw exception strings, device paths, file names and credentials are excluded. Generic exceptions no longer imply a network outage.

The hidden dialog test used a controlled clock. Approval at 75 seconds succeeded, late approval at 121 seconds was rejected, passive expiry closed the dialog and Cancel declined. The diagnostic sink emitted only the four permitted fields. Five targeted pytest cases passed for a redacted child failure, normal driver messaging, simulated GDI sequencing, a stalled driver and worker independence. The three catalogs passed validation with 361 keys each. No earlier manual acceptance cases need repetition.

### Local RC1 acceptance

On 24 December 2026 the author accepted OfficeBridge Server and Windows Agent 0.2.0 RC1 within the agreed local scope. This record supersedes the earlier open retest request. The following results were observed by the author.

| Scenario | Result |
|---|---|
| Local Server, Agent and Web startup and printer publication | Passed |
| Direct PDF upload and printing a version-pinned shared PDF | Passed |
| Ticket selection, queue, status, cancellation and administrator visibility | Passed |
| Kyocera ECOSYS M8124cidn, color, simplex, 600 dpi | Physical output confirmed |
| Kyocera ECOSYS M8124cidn, monochrome duplex from the shared folder | Physical output confirmed |
| Canon LBP621C | Windows queue handoff passed locally. The author subsequently confirmed physical output during the [pilot](#15-pilot-acceptance). |

**Unattended operation.** The disposable launcher alone wraps the spool call with a per-job confirmation dialog. It is outside the repository and both package inputs. In the product the office operator selects and confirms the published devices once. Each active user can submit to a published printer. With Agent running, its print worker checks the local binding, content and ticket, records intent, obtains a server permit for the attempt and proceeds directly to StartDoc. No office-side approval is needed per job. The permit is an authorization check. It remains mandatory. A submitted status records a Windows handoff and cannot guarantee paper delivery.

**Shutdown.** No queued, leased or dispatching jobs remained. The lab Agent closed normally. Its loopback server and launcher exited and the disposable session directory was removed. The reusable lab and sanitized diagnostic evidence remain local. No production service or installed component was changed.

## 14. Signed pre-releases and upgrade procedure

Published on 24 December 2026 from [b6a0931](https://github.com/Wagan/OfficeBridge/commit/b6a0931cbddf9cce688ec7e64ef994f411609e3d). Both Git tags point to that commit. Neither release is stable. Publication did not change the running pilot.

| Component | Package | Bytes | SHA-256 |
|---|---|---:|---|
| [Server](https://github.com/Wagan/OfficeBridge/releases/tag/server-v0.2.0-rc1) | OfficeBridge-Server-0.2.0-rc1-linux-amd64.tar.gz | 54,563,241 | `a3152eaa249ba92ffbaf9de6c72745dc421697163dc57e345418c9c569cf1034` |
| [Windows Agent](https://github.com/Wagan/OfficeBridge/releases/tag/agent-v0.2.0-rc1) | OfficeBridge-Agent-0.2.0-win-x64-Setup.exe | 16,444,773 | `358da103009ad75ebbaa00c335f143708c9bdbccfe1800d1a5dc382332c41f61` |

### Artifact checks

The clean Git export retained the production AppId. The Server builder verified pinned layers and wheels. The manager checked the Linux amd64 image identity, layer digests and API metadata. Archive checksums and application files matched. The 824-entry application layer includes the print module, resources and dependency notices. The Server image ID is `sha256:095596038422b60f2792c8a216e3fba1b155897c650528f0d0d807780707e69a`.

The Agent build used PyInstaller and Inno Setup 7.1.1. The outer PowerShell logging wrapper treated a PyInstaller information message on stderr as an error. After checking the completed payload, the original Inno Setup and checksum steps were run separately with the project's arguments. The bundled PDFium DLL matched the pinned wheel. The payload contained the pywin32 printer and Job Object modules, version data, project license, 67 notice files and the MPL source reference. The license file hashes covered the reviewed PDFium and pywin32 distributions.

The packaged executable ran as the decoder child inside a fresh Windows AppContainer using the production launcher from the same commit. A synthetic single page yielded 34,809,280 pixel bytes. The multiprocessing check used the packaged executable as the Windows child and enumerated the local queues without creating a job. No desktop installation, live Docker switch or physical output test was performed.

Each release has eight attachments including the package, its checksum, manifest.json, manifest.sig, public PEM, DER certificate, certificate checksum and INSTALL.md. GitHub asset sizes and SHA-256 digests matched local artifacts. The existing RSA-3072 key signed each exact manifest using PKCS#1 v1.5 and SHA-256. The current and prior component verifiers accepted the signatures and package hashes. The public updater discovered both tags from the deployed baseline only with RC enabled. Public downloads of both packages and all supporting files passed verification. The Windows installer has no Authenticode signature. Keep the existing independent certificate fingerprint check.

### Pilot upgrade after separate authorization

1. Schedule downtime. Pause Agent and external writes, retain the previous signed bundles and verify available space. Leave the existing Server running for identification. Preserve the WebDAV setting. Check `sudo /opt/officebridge/current/manage.sh status`.
2. Run `sudo /opt/officebridge/current/manage.sh upgrade`. Enter `r` to include release candidates. Confirm with `y` only if the offer is exactly `server-v0.2.0-rc1` and 54,563,241 bytes. The manager creates one verified offline backup. Stop on any verification failure. Keep writes closed until HTTPS, API generation 1, schema 2, Print Schema 1, files, users, settings and the previous Agent connection have been validated under operator control.
3. If interrupted, inspect the transition with `sudo /opt/officebridge/current/manage.sh recover` and follow the [recovery procedure](../packaging/server/README.md#manual-signed-upgrades-from-012). Preserve later changes and print evidence. Never overwrite newer data with a stale snapshot.
4. After the Server passes verification, open the installed Agent as the same Windows user. Back up the profile and retain the prior installer. Select **Include release candidates** and **Check for updates**. Accept only `agent-v0.2.0-rc1`. Allow synchronization to finish and Setup to launch. Complete installation, reopen Agent and check the existing profile, token, startup setting, share and synchronization. Publish only approved printers. Authorized jobs then run unattended. Native IPPS remains disabled.

## 15. Pilot acceptance

On 24 December 2026 the author accepted OfficeBridge 0.2.0 RC1 within the agreed pilot scope. Both components remain pre-releases.

- **Server.** The signed upgrade from 0.1.3 RC1 to 0.2.0 RC1 completed with client access temporarily blocked and one verified offline backup. SQLite integrity and foreign key checks passed. Users, sessions, settings, file records including trash, and audit history matched the snapshot. API generation 1 and schema 2 were retained with additive Print Schema 1. No rollback was needed.
- **Service continuity.** After access reopened, HTTPS login, WebDAV directory listing and a file download with SHA-256 verification succeeded. The existing 0.1.2 RC1 Agent reconnected before its own upgrade.
- **Windows Agent.** The author upgraded the installed office Agent from 0.1.2 RC1 to 0.2.0 RC1 through its built-in update interface. The author confirmed that settings, data, tokens, file synchronization and WebDAV were preserved.
- **Physical output.** The author submitted a PDF through the Web interface from the remote Windows PC over the Internet and confirmed paper output on the office Kyocera ECOSYS M8124cidn. The author traced the initial Canon LBP621C failure to a disconnected network cable. After the author reconnected the cable, the printer produced the expected paper output. Both office printers passed physical printing in the pilot.

### Next step for v0.2.1

Target Server 0.2.1 RC1 with the existing Agent 0.2.0 RC1. Reuse published printers, the queue and the Agent execution path. Preserve API generation 1, SQLite schema 2 and Print Protocol 1 subject to compatibility verification. Retain the strict TLS and PDF-only findings from section 11. Keep native IPPS disabled by default and Web PDF printing available. The [OB51 result](#16-ob51-interactive-profile-check) moves final profile validation to acceptance.

## 16. OB51 interactive profile check

**24 December 2026. Partial result.** The author stopped the exercise because switching users was cumbersome and the second profile could not run the launcher. Cross-profile isolation remains unverified. This check is a v0.2.1 acceptance requirement and does not block Server implementation.

The Windows 11 lab used one machine-wide Alpha queue with Microsoft IPP Class Driver, a loopback-only HTTPS sink and two synthetic print identities. All four strict IPP certificate checks were active. The sink discarded document content. No physical printer or production endpoint participated.

| Observation | Result |
| --- | --- |
| First interactive profile | The queue credential was initially absent. After a Windows authentication challenge, the sink received job 1 as A. Credential Manager contained the queue entry before job 2. Windows reused it after a challenge and the sink received job 2 as A. Both jobs completed at the sink. |
| Second interactive profile | A distinct ordinary Windows account reached its own desktop. Windows blocked the PowerShell script invoked by B.cmd under that profile's execution policy. The launcher stopped before credential inspection or submission. No job request reached the sink from B. |
| Scope of evidence | Both received jobs included requesting-user-name. OB51 did not establish independent ownership with conflicting names, cross-owner access denial, or selective revocation with B still printing. The earlier protocol checks in section 10 and single-profile revocation observation in section 11 retain their original scope. |

**Cleanup.** The listener stopped. The temporary session, account, profile, queue, port, stored credential, temporary secrets and certificate trust were removed. The original IPP policy state, seven queues, fifteen ports and default printer were restored. PowerShell execution policy was unchanged. The reusable lab remains outside the repository.

**Acceptance gate.** Use two genuine interactive Windows profiles and standard print dialogs on the same queue, without requiring user-run PowerShell scripts. Verify that B cannot reuse A's saved credential and can print with B's own credential. Confirm ownership from authenticated identity even with identical or misleading requesting-user-name values. Check job listing, status, document submission and cancellation across owners. Revoke A with credentials still cached and confirm that new A operations fail while B can still print. Keep general rollout conditional on these results.

## 17. Server 0.2.1 RC1 implementation

**Source status, 24 December 2026.** This section supersedes the earlier codec shortlist and the v0.2 limitations for development sources only. The deployed v0.2.0 pilot is unchanged. The gateway is disabled by default. See the [operator instructions](../packaging/server/README.md#native-windows-printing-over-ipps). The [interactive acceptance gate](#16-ob51-interactive-profile-check) remains open.

### Transport and format

- [Gateway](../server/ipp.py) shares the existing HTTPS listener, FastAPI application and print worker. An administrator enables it on the canonical HTTPS host. The server matches the pinned host, raw path, published 32-digit hexadecimal ID, IPPS URI and optional job number. The canonical address is `ipps://<host>:443/ipp/printers/<id>`. The standard IPPS port can be omitted from the body URI. Job URIs add `/jobs/<number>`. Browser API POST protection remains in place. The native route rejects browser origins and ignores Web cookies.
- The [binary codec](../server/ipp_codec.py) implements the required [RFC 8010](https://www.rfc-editor.org/rfc/rfc8010.html) subset using Python standard-library primitives. It accepts IPP 1.1 and 2.0, single-document PDF and flat attributes. It preserves the protocol version and correlation ID, writes repeated job groups separately and consumes length-prefixed fields across HTTP chunks. It rejects collections, oversized or truncated fields and ambiguous duplicate names. Only requested-attributes supports continuations. No claim of IPP Everywhere or Mopria certification.
- The inspected BSD-licensed ippserver 0.2 lab codec hardcodes response version 1.1, merges repeated job groups by dictionary key and reads declared field lengths without checking complete reads. It stays outside the product. A libcups callback adapter would require a pinned Linux shared library, ABI checks and cross-platform packaging changes. The small bounded codec avoids those requirements and adds no third-party dependency. Reassess libcups before extending the protocol beyond this scope.
- The operation set is Get-Printer-Attributes, Validate-Job, Create-Job, Send-Document, Print-Job, Get-Job-Attributes, Get-Jobs and Cancel-Job. Printer attributes reflect published standard media, orientation, color, sides, resolution and effective copy limits. Only PDF is advertised. The gateway checks the MIME type and signature and streams bytes unchanged to private staging. It neither rotates pages nor expands copies. Agent applies the ticket once through its existing driver path. Unsupported print settings are rejected. The effective device output still needs native acceptance.
- The prefix is limited to 64 KiB and 512 parser iterations. Twelve concurrent native requests and four shared upload reservations bound work per process. Existing total and idle upload timeouts apply. A chunked upload reserves at most the available print budget. A body with known length reserves its actual document bytes. Authentication and transport errors use HTTP. Once a usable header is available, IPP operation failures return binary status codes.

### Identity and queue

- Minimal anonymous discovery returns a synthetic printer name, stable URI-based UUID and technical capabilities. Job operations require HTTP Basic over HTTPS using an independent random alias and generated 192-bit password. Only the SHA-256 verifier of the high-entropy secret is stored. Web displays it once for up to 60 seconds. Credentials are checked against active users, including at the end of a streamed submission. Failed attempts are limited to 30 per alias and 300 overall in a rolling minute per process. Missing credentials receive a challenge. Malformed credentials share a failure bucket.
- Issue, rotation, revocation, activation and disablement are audited without secrets. Rotation, revocation and account blocking invalidate the relevant credentials and open reservations. Disabling IPPS clears all native credentials and incomplete reservations. Cancel accepted work separately. The authenticated principal owns the job irrespective of requesting-user-name. Native lists are personal. Administrators can inspect and cancel individual jobs and use the existing Web queue for overall supervision.
- Additive tables ipp_site, ipp_keys and ipp_links retain SQLite schema 2 and Print Schema 1. A persistent autoincrement IPP number maps to a preallocated internal job ID. An empty Create-Job reservation counts against waiting capacity and expires after ten minutes. Completed mappings follow job history retention. Only the existing print_jobs table feeds Agent. Existing quota, immutable publication snapshot, SHA-256, lease, dispatch permission, cancellation and uncertain-outcome rules apply.
- Repeating Send-Document for the same reservation verifies the digest and size and returns the original job status. Changed content is rejected. For a new submission, identical owner, destination, normalized ticket and PDF digest within ten minutes place the new job on hold. The owner can explicitly release it in Web or cancel. Held payloads consume quota, expire and never enter automatic dispatch. Request IDs are correlation values only. Re-rendered PDFs with different bytes and retries beyond the window cannot reliably be distinguished from intentional new work.
- Spool submission maps to completed with [queued-in-device](https://www.rfc-editor.org/rfc/rfc8011.html#section-5.3.8) and an explicit message that physical output is unconfirmed. Uncertain execution remains stopped. Marked snapshot recovery disables IPPS, clears credentials and prevents automatic replay. Resolve held jobs before a planned downgrade.

### Verification and remaining acceptance

Targeted pytest runs passed 39 distinct cases after fixes. The 11 [gateway cases](../tests/test_ipp.py) cover fragmented framing, real HTTPS challenges, user isolation, spoofed names, rotation, revocation during streaming, queue routing, replay, holds, limits, timeout, restore, headless Web controls and unchanged Windows Agent execution with fake decoding and spooling. Related checks covered the shared print queue, API and WebDAV compatibility, languages, signed update fixtures and RC discovery. The installed-bundle fixture now treats 0.2.1 as current and rejects 0.2.0 metadata. No new release was signed or installed.

The existing laboratory ippserver wheel independently encoded requests and parsed responses for discovery, validation, creation, document submission and status against the application in memory. This was a codec check. It did not qualify the native Windows driver against this candidate. For the subsequent Windows driver results see [local acceptance](#18-local-native-ipps-acceptance). Strict client TLS policy must be verified by the operator. Server cannot enforce Windows trust policy remotely. Do not disrupt the author's desktop or repeat OB51.

## 18. Local native IPPS acceptance

On 24 December 2026 the author completed the single-profile Windows 11 acceptance scenario against Server 0.2.1 RC1 from `5fd36b1134237540d13e703c6a6febecd8956cf3`. Both queues connected through the Microsoft IPP Class Driver over loopback HTTPS with strict IPP TLS checks enabled. The temporary OfficeBridge user obtained personal print credentials through Web. The unmodified Agent 0.2.0 RC1 print worker used the existing queue, execution journal and PDF decoder with virtual devices and a synthetic output sink.

| Action | Observed result |
| --- | --- |
| Word to LAB Alpha | Job 1 reached the Alpha sink as one portrait A4 page at 300 dpi. |
| Excel to LAB Beta, landscape, two copies | Windows submitted jobs 2 and 3 with distinct PDF hashes. Each contained one landscape A4 page with a one-copy ticket at 600 dpi. Both reached Beta once, yielding two virtual copies in total. |
| Repeat Word to LAB Alpha | Job 4 completed without another credential prompt. |
| Revoke and submit again | Web returned HTTP 200. One revocation audit event was recorded and no print verifier remained for the user. Alpha challenged the next Validate-Job and returned HTTP 401 again when Windows supplied cached credentials. The author confirmed the sign-in rejection. Windows retained the unsuccessful attempt in its local queue with a print error. No fifth OfficeBridge job or reservation was created. |

All four accepted jobs belonged to the temporary user and reached `submitted` in the shared queue. The virtual sink consumed the rendered output. This test provides no physical output evidence for native IPPS.

**Harness correction.** The original Playwright launcher silently dismissed the Web confirmation dialog. No revocation POST occurred on that click. An isolated browser test reproduced the missing request and verified both cancellation and confirmation. The reusable launcher now asks the operator explicitly. A temporary in-page confirmation allowed the live session to call the unchanged production revoke API without reinstalling queues or repeating successful tests. The temporary page change was removed.

**Remaining scope.** Cross-profile Windows credential isolation and continued access for a different profile after individual revocation remain unverified. Keep IPPS disabled by default. This result covers the local single-profile scenario only. The production pilot, physical devices and published releases were unchanged.

## 19. Signed Server 0.2.1 RC1 release

[Server 0.2.1 RC1](https://github.com/Wagan/OfficeBridge/releases/tag/server-v0.2.1-rc1) was published as a GitHub pre-release from a clean export of `2a0f3d5736980e121f687a3700addad27a19f379`. The author confirmed that the local lab was stopped and Windows settings restored. Cleanup is complete. Acceptance remains limited to one Windows profile and virtual output.

- `OfficeBridge-Server-0.2.1-rc1-linux-amd64.tar.gz` is 54,574,568 bytes.
- SHA-256 `601fa6c43218d324d839420cf178187ff8f84b57194f58ca8d294a541afd83ae`
- The package passed internal checksum and OCI image identity checks. The application layer matched the build inputs, including the IPPS gateway and codec, Web assets, English, Russian and Armenian resources and bundled dependencies.
- All eight public assets matched the local files. The unchanged Server 0.2.0 RC1 updater discovered the release on the RC channel and verified the pinned certificate, RSA-3072 manifest signature, package size and SHA-256. Agent 0.2.0 RC1 remains unchanged. API generation 1, SQLite schema 2 and Print Protocol 1 are retained.

### Upgrade from Server 0.2.0 RC1

1. Obtain deployment approval. In the maintenance window, check free space, retain the previous signed bundle and image, drain print work, pause synchronization and block client writes. Leave the service running for identification.
2. Run `sudo /opt/officebridge/current/manage.sh upgrade`. Select `r`. Confirm with `y` only for `server-v0.2.1-rc1` and the size above. The manager stops the service and verifies one offline backup. Stop on any failure and keep writes blocked for recovery.
3. Before restoring access, verify the running version, database integrity, HTTPS, login, files, WebDAV, Agent connectivity and print queue. Leave IPPS disabled pending separate approval. Follow the [operator instructions](../packaging/server/README.md#native-windows-printing-over-ipps) for proxy configuration and strict Windows TLS validation. No VPS upgrade was performed as part of publication.

## 20. Pilot Server upgrade

On 24 December 2026 the signed manager upgraded the pilot Server from 0.2.0 RC1 to the exact 0.2.1 RC1 release in section 19. The signed source revision, archive length and SHA-256 matched the approved values. There were no active print jobs. The manager verified one offline data and configuration backup and retained the previous signed release for recovery.

Before reopening, SQLite integrity and foreign keys passed. All file hashes matched. The file and trash index, users, sessions, settings including the Agent token, audit history, print configuration, two printer publications and both submitted job records matched the snapshot. Public HTTPS, administrator login, Files, a verified download and authenticated WebDAV PROPFIND passed after reopening.

The existing Agent 0.2.0 RC1 resumed synchronization heartbeats and print worker polling without an update. The version comes from the deployment record. API generation 1, SQLite schema 2 and Print Protocol 1 remain in use. The Web PDF queue and both printers were available. No print job was submitted. IPPS remained disabled during the upgrade. The author subsequently enabled it for the physical pilot described below.

## 21. Physical IPPS pilot acceptance

The author accepted Stage 5.1 in a controlled single-user environment. The remote Windows PC was on a different network from the office printers. The author enabled all four IPP TLS certificate checks on the client, enabled IPPS in the Server administration interface and obtained personal print credentials. Windows connected both printers through `Add-Printer -IppURL`. No additional client software, restart or user switch was required.

| Application | Office printer | Physical output confirmed by the author |
| --- | --- | --- |
| Microsoft Word | Kyocera ECOSYS M8124cidn | Printed successfully |
| Microsoft Excel | Canon LBP621C | Printed successfully on A4 in landscape orientation |

The pilot runs Server 0.2.1 RC1 and Agent 0.2.0 RC1 with API generation 1, SQLite Schema 2, Print Schema 1 and Print Protocol 1. Both components remain pre-releases. IPPS is enabled for this pilot and remains off by default.

Both original functional goals are met in the pilot. Users can access shared files through a mapped WebDAV drive and print directly from Windows applications over IPPS. The physical results apply to one Windows profile. Isolation of saved credentials across Windows profiles and continued access for a second profile after revocation remain unverified.
