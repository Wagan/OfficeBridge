# OfficeBridge v0.1.3 — WebDAV

**Accepted by the author within the agreed pilot scope on 24 December 2026.** [Server 0.1.3 RC1](https://github.com/Wagan/OfficeBridge/releases/tag/server-v0.1.3-rc1) retains API 1, schema 2 and compatibility with Agent 0.1.2 RC1. See [pilot acceptance](#7-pilot-acceptance) for results on the target PC.

## 1. Check the target client first

Native drive mapping is conditional. Microsoft [deprecated WebClient](https://learn.microsoft.com/en-us/windows/whats-new/deprecated-features/) and says it does not start by default. [Microsoft 365 Apps can block Basic sign-in prompts](https://learn.microsoft.com/en-us/microsoft-365-apps/security/basic-authentication-prompts-blocked) in Word and Excel. Successful Explorer access alone cannot establish Office editing support.

1. Record the Windows edition/build, Office edition/channel, available drive letter, WebClient availability and effective organizational policies. Use `Get-Service WebClient` for inspection. Check outbound HTTPS, proxy support for DAV methods, DNS and certificate trust. Do not change service settings, registry values, trust zones or Office security policy without approval.
2. The author confirmed that WebClient is running. Native checks are deferred until the working candidate is ready. Use a trusted endpoint, disposable documents and an ordinary OfficeBridge user. In Explorer choose **This PC → Map network drive**, select an unused letter, enter `https://files.example.org/dav/` and choose different credentials. A command-line alternative is `net use W: https://files.example.org/dav/ * /user:alice /persistent:no`. The asterisk prompts for the password. Disconnect with `net use W: /delete`. Test reconnection separately before enabling persistence.
3. Check effective [WebClient limits](https://learn.microsoft.com/en-us/iis/publish/using-webdav/using-the-webdav-redirector). Microsoft documents defaults of 50,000,000 bytes per transfer and 1,000,000 bytes of collection attributes. The pilot server permits 128 MiB per file. The lowest applicable limit wins. Test both directions around the actual client boundary and list a representative large folder. Report limits without silently raising them.

If policy or missing WebClient prevents mapping, stop and report the constraint. If only direct Office editing fails, offer Explorer copy-out and explicit upload or the browser as a fallback. Agree any alternative authentication or client separately.

## 2. Integrate with the existing server

**Preferred approach.** Mount [WsgiDAV](https://wsgidav.readthedocs.io/en/stable/) under `/dav/` in the existing FastAPI/Uvicorn process through [a2wsgi.WSGIMiddleware](https://fastapi.tiangolo.com/advanced/wsgi/). Keep one process, one HTTPS listener and the existing Nginx route. Use a custom DAVProvider, collection/file resources and domain controller. Disable anonymous access, directory browser, sample shares, debug logging and filesystem providers. Never expose the object directory.

WsgiDAV supplies DAV parsing, XML responses, preconditions and lock management. The adapter bridges its synchronous interface to ASGI. [WsgiDAV](https://pypi.org/project/WsgiDAV/) uses MIT and [a2wsgi](https://pypi.org/project/a2wsgi/) uses Apache-2.0, both compatible with this project. At implementation, review transitive dependencies, pin hashes, retain notices and update server requirements and the explicit package list in `packaging/server/build.py`. Evaluate a native ASGI library only if the bridge fails streaming, cancellation or atomicity checks. Avoid a separate DAV daemon or hand-written protocol stack.

**Authentication.** Challenge with Basic only over verified HTTPS on the DAV route. Use the existing case-folded login, active account, roles and `store.matches` password check. Both roles have ordinary shared-folder access. Reject agent tokens and browser cookies as DAV credentials. Limit failed attempts and concurrent scrypt work, recheck access before committing and test revocation on an open drive. Keep credentials, authorization headers and lock tokens out of logs. Retain origin checks, prevent active content from running in the browser origin and keep the JSON API's existing protections.

**Proxy and discovery.** Preserve Host, HTTPS scheme, DAV headers, request streaming and certificate checks on both hops. Verify prefix handling, encoded names, absolute Destination and trailing slashes without redirects. Test Windows probes at the site root and share root. Give root OPTIONS only the minimal discovery response if required. Advertise only supported methods and [MS-Author-Via](https://learn.microsoft.com/en-us/openspecs/windows_protocols/ms-wdvse/c99757e4-ea88-49a6-bae5-c6297a024c99). Keep the web home page and API routes intact.

## 3. One storage and concurrency model

Extract the shared operations from `server/app.py` into a small server-local service used by both interfaces. Reuse `server/store.py` and `server/objects.py`. The current upload flag, download count and deferred cleanup state belong to the FastAPI application. Coordinate them across DAV worker threads and async handlers with one shared guard and short SQLite transactions. Never hold a database write transaction across network I/O. Bound workers, XML size, listing depth and body timeouts. Verify streaming and cancellation before enabling writes.

| DAV operation | OfficeBridge behavior |
|---|---|
| OPTIONS, PROPFIND, HEAD, GET | Resolve active entries by parent and folded name. Return escaped hrefs, type, size, timestamps and strong file ETags from entry ID and SHA-256. Support Depth 0 and 1, reject unbounded enumeration. Verify objects before streaming and honor byte ranges where required. |
| MKCOL, PUT | Validate each decoded segment with existing NFC and Windows naming rules. Stage bytes through Pending, compute SHA-256, check length, timeout, quota and preconditions again before publication. Discard aborted writes. Never expose a partial upload. |
| MOVE, COPY | Validate both parents, same origin and share, overwrite rules, descendants and locks. Extend same-parent rename to atomic reparenting. Copy files into independent managed objects. Reject unsupported recursive operations explicitly. |
| DELETE | Use the existing grouped recycle-bin operation, including nested folders. Leave restoration, cleanup policy and permanent purge in their existing interfaces. |
| LOCK, UNLOCK, PROPPATCH | Support exclusive write locks, refresh, expiry and release. Test locks on new names. Support only required safe properties and report unsupported changes accurately. |

Reject traversal, ambiguous encoding, separators inside segments, reserved names, case collisions and moves outside the share. Apply quota to active, trashed, pending and held bytes, including temporary Office copies. Audit the authenticated actor and operation and advance the existing revision once per committed content or namespace change. Keep API clients' X-Revision checks and the agent's conflict-copy logic unchanged.

## 4. Protect Office saves and concurrent edits

- Follow [RFC 4918](https://www.rfc-editor.org/rfc/rfc4918) and [HTTP preconditions](https://www.rfc-editor.org/rfc/rfc9110). Check If, If-Match, If-None-Match and Overwrite on the relevant resources. Revalidate source and destination identities at commit. Refuse stale writes (412), conflicting locks (423), namespace conflicts (409), oversized files (413) and insufficient quota (507). Refuse unguarded replacement when freshness cannot be established. Preserve the existing version and let the user save a separate copy.
- Share WsgiDAV's in-memory lock manager with all server mutation paths. Check the authenticated owner and token, parent membership and affected descendants, including browser edits, agent uploads and restore. Serialize lock changes with final commit checks. API clients without DAV tokens receive a compatible conflict response. Verify retry and preservation of local edits. Server locks cannot prevent offline edits on the office PC. After restart require fresh validation before replacement.
- Exercise Word and Excel separately. Observe sanitized method sequences for open, edit, save, Save As, rename, close and reopen. Check owner files, temporary files, lock renewal, competing editors and interrupted saves. Use [provider hooks](https://wsgidav.readthedocs.io/en/stable/_modules/wsgidav/dav_provider.html) for atomic replacement. Avoid the [generic delete-before-copy fallback](https://github.com/mar10/wsgidav/blob/master/wsgidav/request_server.py). A multi-request save can expose intermediate files to polling. Verify this explicitly before considering any narrow staging exception. Do not silently hide user files or promise coauthoring.

## 5. Delivery and acceptance

1. **Feasibility.** Verify native mapping, authentication, iteration and read access first. The author approved full implementation ahead of practical Office checks.
2. **Shared mutations and locks.** Add targeted provider, proxy and integration cases for both roles, Unicode names, revocation, conflicts, interrupted transfers, quota, bin restore, audit and lock expiry. Reuse existing storage, transfer and agent tests where affected. Keep new UI messages in the shared English, Russian and Armenian catalogs.
3. **Acceptance.** On the target Windows and Office versions, verify both directions between Explorer, browser and Agent 0.1.2 using hashes and revision checks. Require independently verified Word and Excel saves, reopen and safe concurrent edits before claiming direct editing support. Record unsupported cases separately. No production fault injection.
4. **Release.** Document mapping and limits in the three READMEs. Keep DAV opt-in for the pilot. Under separate approval, verify signed updates from 0.1.2 through the agent UI and server upgrade command when the respective candidates exist. Preserve the previous build and a verified offline backup. Disable DAV first if necessary and reconcile later writes before any restore.

## 6. Implementation and evidence · 23 December 2026

**At implementation time.** Server metadata was 0.1.3 RC1 and Agent metadata remained 0.1.2 RC1. Native trials followed deployment as recorded below.

- `server/webdav.py` connects WsgiDAV 4.4.1 and a2wsgi 1.10.11 to the existing ASGI application. Authentication runs before WSGI dispatch so the library receives the verified principal without the password or browser cookies. The gateway limits concurrent password checks and requests. It uses the library's in-memory locks and protocol handlers, with provider-specific atomic MOVE, COPY and grouped deletion.
- `server/exchange.py` shares staging, final authorization, quota checks, object publication, revision and cleanup with `server/app.py`. The ASGI handlers never wait for the DAV writer lock. No schema migration, synchronization algorithm change, additional service or separate storage is required. The server package includes both modules and seven additional pinned wheels. License review covered MIT, Apache-2.0, BSD-3-Clause and the Python Software Foundation license. Check actual distributed notices again before release.
- The [operator guide](../packaging/server/README.md#webdav) covers activation and rollback. With WebDAV enabled the Files view shows the HTTPS address in all three languages. Use one process. Locks expire within one hour unless refreshed and disappear on restart. A PUT requires Content-Length. Replacement requires an exact If-Match or a valid lock. A MOVE or COPY onto an existing file requires a destination lock. File COPY, directory MOVE and Win32LastModifiedTime are supported. Recursive COPY and arbitrary dead properties are excluded. Depth 1 listings are bounded at 4,096 entries.
- Save sequences were tested with synthetic bytes and HTTP methods. An unmapped LOCK initially failed when the library resolved the lock root. The provider now exposes a request-local placeholder and publishes the empty resource only on successful acquisition. The focused case passed after correction. Temporary files in a multi-request save can be visible between requests. A client that cannot supply a required condition may receive 412. Retain the edited copy and use a new name.

### Local verification

Commands used the project virtual environment with `python -B -m pytest -q -p no:cacheprovider --tb=short`. Counts overlap across runs.

| Scope | Result |
|---|---|
| Server, transfers, recycle bin, storage, locales, server package, browser, agent and updates with the unrelated publication and installer cases filtered out | 219 passed, 3 historical archive cases skipped, 4 deselected |
| Final affected cases after corrections, including DAV, proxy, manager configuration, transfers, recycle bin, locales and browser update controls | 71 passed |
| Additional Edge drive-address checks across en, ru and hy and refusal of blind MOVE/COPY replacement with browser content isolation | 2 passed |
| `python -I -B officebridge_i18n.py --check`, `node --check web/app.js`, `python -m pip check` | 310 keys per language, valid JavaScript and consistent dependencies |

The verified loopback Nginx test exercised OPTIONS, PROPFIND, a 2 MiB PUT, absolute Destination MOVE and matching GET. Direct HTTPS tests covered both roles, revocation, path boundaries, ranges, ETags, lock refresh and expiry, conflicts with the existing agent and API, cleanup after an interrupted transfer, quota, audit, restoration and an Office-style temporary replacement. No installer, server archive or release was created.

## 7. Pilot acceptance

On 23 December 2026 the administrator upgraded Server 0.1.2 RC1 to 0.1.3 RC1 with one command and interactive confirmation. The signed manager created one verified offline backup. WebDAV was enabled after the upgrade. The existing Agent 0.1.2 RC1 reconnected.

On 24 December 2026 the author accepted the WebDAV pilot on the target PC. Windows mapped O: without additional software. The author worked with files and nested folders containing spaces, Latin letters and Cyrillic letters. Word, Excel and PowerPoint each supported creating, opening, editing and saving new and existing documents directly on the drive. Text files, images and the other applications tried also worked.

**Initial observation.** Opening files initially failed when a file or ancestor folder name contained a space. The author could no longer reproduce this on the same RC1 during repeat trials. The cause remains unknown. No server or agent change was made and no RC2 is planned for this issue. These results apply to the tested environment.

### Earlier local regression checks

Local RC1 checks used synthetic data. A Windows WebClient UNC read against a temporary loopback HTTP harness with simulated ASGI HTTPS and test authentication sent %20 for spaces and returned the expected bytes. Separately, verified HTTPS through the supplied Nginx configuration passed a 2 MiB upload, MOVE with an absolute Destination, PROPFIND, HEAD and GET with a Cyrillic folder and special characters. The proxy uses proxy_pass without a URI suffix. The gateway compares the strictly decoded raw path to the ASGI path. a2wsgi passes the decoded path through WSGI string conversion. WsgiDAV quotes href values and decodes Destination separately.

The 13 cases in `tests/test_webdav.py` and the WebDAV case in `tests/test_server_proxy.py` passed, including nested spaces, literal percent sequences, plus signs, lock refresh and temporary replacement. These checks did not reproduce the initial report. Preserve the distinction between `a%20b` (a space on the wire) and `a%2520b` (literal percent followed by 20 in the name).
