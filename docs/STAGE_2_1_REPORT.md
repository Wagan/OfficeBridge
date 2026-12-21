# OfficeBridge v0.1 — Stage 2.1 Multilingual Support

Author: Vagan Sarukhanov
Company: Magnetoring LLC (Armenia)
Email: vagan@magnetoring.am

18.12.2026 · [Approved plan](STAGE_2_1_PLAN.md) · [Specification 1.2](SPECIFICATION.md)

**Stage 2.1 accepted with one known non-critical limitation.** The author and architect completed manual acceptance. The Windows agent still has a keyboard shortcut issue under the Russian layout. The author deferred further fixes until future interface work.

## Files

| Area | Modified files |
|---|---|
| Server | `server/app.py`, `server/store.py`, `server/__main__.py`, `server/migrate.py`, `server/objects.py` |
| Windows | `agent/desktop.py`, `agent/office_sync.py`, `agent/windows.py` |
| Browser | `web/index.html`, `web/app.js`, `web/style.css`, `web/sha256.js` (comments only in the hash implementation) |
| Launchers | `start_agent.bat`, `start_server.bat`, `start_test_agent.bat`, `start_test_server.bat` |
| Regression tests | `tests/test_agent.py`, `tests/test_launcher.py`, `tests/test_server.py`, `tests/test_shutdown.py`, `tests/test_web.py` |
| Documentation | `README.md`, `docs/STAGE_2_1_PLAN.md` (existing approved working copy, still untracked at the baseline) |

New files are `officebridge_i18n.py`, `locales/en.json`, `locales/ru.json`, `locales/hy.json`, `tests/test_locales.py`, `README.ru.md`, `README.hy.md`, `CONTRIBUTING.md` and this report, `docs/STAGE_2_1_REPORT.md`. Existing source dates and attribution were retained. Russian comments and docstrings were translated. The non-English fixture in `tests/test_storage.py` is intentional historical data. No change to that file was needed. License and dependency files are unchanged.

## Implementation

- **253 keys per language, 759 translated values in total.** English, Русский and Հայերեն share a flat set of stable English identifiers in UTF-8 JSON. The shared Python module discovers regular files beside the module, independent of the working directory. Both Python applications use immutable in-memory catalogs. The agent can translate offline. Future bundles must include the complete directory alongside the helper.
- **Validation.** The standalone command checks UTF-8, JSON, duplicate and reserved keys, file names, metadata, required catalogs, exact key sets, nonempty plain text and counts of simple named parameters. It rejects markup, common script and event-handler patterns, expressions and unsafe paths. The runtimes never evaluate translations. Substitution is single-pass, and the browser uses text and safe DOM properties. On startup, an unusable secondary catalog is skipped. Individual missing or invalid values fall back to English. An unreadable or malformed English base prevents startup. Restart the relevant process and reload the page after editing resources.
- **Server.** Public same-origin `GET /locales` returns the validated catalog maps under the existing HTTPS, no-store and CSP rules. No input path is accepted. Application errors retain HTTP status and legacy Russian `detail`, adding `message_id` and `params` (currently empty). Framework validation arrays remain intact. New audit rows store stable IDs in the existing action column. Known historical Russian labels map to IDs on read. Administrators receive both `action_id` and legacy `action`. Unknown entries remain plain text. Historical rows and actor, target and timestamp fields are preserved. No schema migration was needed.
- **Browser.** The selector works before and after sign-in. A saved origin-specific `officebridge.language` overrides browser preferences. Otherwise the first available primary language wins, then English. Without storage the choice remains in memory. Loading failures retry the resource read. Switching redraws the current view locally, preserving inputs, folder, tab and one-time token. Dates and numbers use browser locale formatting.
- **Windows.** The read-only selector uses a saved profile language first, then the Windows preferred UI language list and English. An unavailable explicit choice falls back to English. The language-only write atomically updates the last saved profile, preserving the DPAPI secret and ignoring pending edits. The existing worker passes message IDs and parameters through its queue. Tk renders status and up to 500 log entries, including previous errors and recovery, in the chosen language. Retry timing and deduplication are independent of displayed text.
- **Unchanged data rules.** Language selection does not start synchronization, change credentials or transfer files. File names, hashes, revisions, `state.json`, the existing `.officebridge\Корзина` location and the `конфликт` naming marker retain their meanings. Authorization, TLS verification, storage, hashing, deletion and conflict algorithms remain in place. Console and Python-backed BAT messages default to English and accept `OFFICEBRIDGE_LANG`. Missing-runtime diagnostics use English.

## Initial automated verification

Windows, Python 3.12.10 in the existing virtual environment, Microsoft Edge via Playwright and Node.js v24.21.0. All database, profile, file and certificate fixtures were synthetic and isolated. Tests used local HTTPS with certificate validation. No packages were installed, no trust settings or real startup registrations were changed and no production services or data were used.

| Command from the repository root with the virtual environment active | Final result |
|---|---|
| `python officebridge_i18n.py --check` | Passed, three languages with 253 keys each |
| `python -B -m pytest -q -p no:cacheprovider --tb=short` | **93 passed in 42.83 seconds**, 62 original regression cases and 31 new cases. No skips or failures |
| `node --check web/app.js` | Passed |
| `python -m pip check` | No broken requirements |
| `git diff --check` | Passed for tracked changes |

The 62 original scenarios retain coverage of HTTPS, permissions, sessions, revocation, migration and rollback safeguards, transfers, quotas, SHA-256, conflicts, deletion safety, recovery, BAT startup, Ctrl+C and browser operations. Language-sensitive checks now select Russian explicitly or verify both the HTML binding and Russian resource. Active synchronization checks additionally compared the worker, saved settings including the protected secret, and state bytes across language switches.

New cases cover standalone checking without site packages, automatic discovery of a temporary fourth language, malformed catalogs and placeholders, runtime fallback, public resources, middleware and API failures, old and new audit entries, Windows preferences, Tkinter profiles with and without a secret, and HTTP fallback with old servers. Edge exercised all three languages at 375 CSS pixels, a failed catalog fetch and retry, mixed-script nested names, a visible token, draft inputs, localized errors, persistence, blocked browser storage and no network requests during switching. Python and JavaScript preserved placeholder-like file names. Tkinter returned Armenian widget text. A separate hidden-window measurement requested 617 × 523 pixels in each language on this machine, within the initial 730 × 610 window. The desktop entry module also loaded from an unrelated working directory.

The first regression run exposed a collision between the migration placeholder `{key}` and the translation function argument. Positional-only arguments fixed it. Repeated Tk initialization under pytest capture also failed on this Windows host. The new profile tests now use separate Python processes, each with its own Tcl interpreter. Both failures were resolved before the final full run.

### Mixed-version verification

The isolated reference was extracted with `git archive --format=zip e73dde80854b1f7324e05de4b1079b834d0ff994` into a temporary directory. A separate local verification harness ran each server from its own source tree with a temporary database, test administrator, fresh localhost certificate and ephemeral loopback port. Each agent ran in a separate Python process from the opposite tree, with a temporary share and profile. No Git checkout or live migration was involved.

| Agent | Server | Result |
|---|---|---|
| Reference | Stage 2.1 | Passed |
| Stage 2.1 | Reference | Passed |

Both directions verified token authentication, heartbeat, simultaneous initial upload and download, reuse of saved state after process restart, divergent edits to one file, preservation of both byte sequences, matching SHA-256 and downloaded bytes for all three resulting files, and HTTP 401 after token revocation. These two runs are separate from the 93 pytest cases. The scope was the synchronization client and API. The web assets are served together with their matching server.

## Manual results and follow-up on 18.12.2026

The author and architect completed the main manual review. They reported that Ctrl+V failed in the token field while Shift+Insert worked. During the first conflict experiment, F5 did not show the expected files and Ctrl+Shift+R appeared to help. **The repeated manual conflict experiment succeeded. The cause of the first unsuccessful experiment remains undetermined.** No original network trace, JavaScript console log or synchronized timestamps were available to attribute that observation to caching, request ordering or the time of the agent cycle.

### Windows shortcuts

In an isolated Windows desktop, Tk 8.6.15 mapped Ctrl+V to the Latin keysym `v`. Generating the same Windows virtual key 86 under the installed English and Russian layouts inserted the test text in English and inserted nothing in Russian before the fix. Shift+Insert succeeded in both layouts. The Russian layout produced a different keysym. This reproduces the symptom without establishing which layout was active in the author's original session.

`agent/desktop.py` now binds Ctrl+A/C/V/X by Windows virtual key on the server address, token, folder, certificate and interval entries. It dispatches Tk's select-all, copy, paste and cut virtual events once. Tk still masks the token when copied or cut. Shift, Alt/AltGr, disabled and read-only controls retain their default bindings. No custom clipboard storage, token persistence changes or synchronization commands were added.

In the first diagnostic probe, replacing the Tcl clipboard command alone did not intercept Tk's selection reader. A masked temporary entry read the Windows clipboard and the probe printed only the inserted character count. Clipboard contents were neither logged nor changed. The reproduction was repeated with synthetic text after intercepting the selection reader as well. The regression test substitutes both clipboard paths before exercising the fields.

`tests/test_locales.py` adds a separate-process keyboard test on a disposable desktop. In automated tests using generated key events, all five entries passed the four commands, masked copy/cut, Shift+Insert and non-editable state checks with English and Russian layouts. Simulated non-Latin key labels also exercised the layout-independent dispatch. **An Armenian keyboard layout was not installed on this machine.** The manual retest did not cover an actual Armenian keyboard layout. The Armenian language of the application and the active Windows keyboard layout are independent.

### Browser refresh investigation

The isolated harness ran a temporary HTTPS server and agent with synthetic data. A separate Windows desktop hosted headed Edge. Sending shortcuts through the page keyboard alone did not reload the document, so native Windows key messages were sent to the isolated browser window. Each test created another divergent edit, completed the agent cycle and compared the API revision, file names, both versions' bytes and SHA-256 with the rendered list. The counts below are cumulative.

| Action | Observed requests | API and displayed revision | Files shown |
|---|---|---|---|
| Refresh button | One GET of `/api/state` | 3 | 2 |
| F5 | Document, CSS, both scripts, `/locales`, then `/api/state` | 6 | 4 |
| Ctrl+Shift+R | Same resources and one state read | 9 | 6 |

All observed application responses had `Cache-Control: no-store`. No JavaScript page errors were recorded. The button redraws the current folder. A document reload starts on the Files tab at the shared root. Reopen any nested folder before comparing results. Playwright routed requests through an HTTPX client verifying the temporary certificate. Request interception affects browser caching, so these checks cannot rule out a cache issue in an ordinary persistent browser profile. No cache headers were changed.

Two separate behaviors were demonstrated.

1. **Out-of-order responses in one document.** Holding an older response while a second refresh completed caused the list to regress from revision 10 to 9 and hide a new file. `web/app.js` now ignores superseded state reads and invalidates outstanding reads on sign-out. Repeating the delay kept revision 10 and the file visible. A navigation creates a new document, so this finding alone does not explain the original F5 observation.
2. **Reading before the transfer completes.** F5 before the next agent cycle returned revision 10. After that cycle the server held revision 11 and the existing page still showed its last snapshot, revision 10. Refresh then displayed revision 11. The web page does not poll automatically. The agent interval, protocol and conflict handling are unchanged.

`tests/test_web.py` adds a regression test with a real agent conflict, a deliberately delayed response, the Refresh button and normal and cache-bypassing browser reloads via the DevTools protocol. The native shortcut experiment above was run separately.

### Final automated verification

- `python -B -m pytest -q -p no:cacheprovider --tb=short` passed **95 tests in 43.92 seconds**. All 93 previous cases and both new regressions passed, with no failures or skips.
- `python officebridge_i18n.py --check` passed for three languages and 253 keys per language. `node --check web/app.js` and `git diff --check` also passed.
- Follow-up changes are confined to `agent/desktop.py`, `web/app.js`, `tests/test_locales.py`, `tests/test_web.py` and this report. No changes were made to the server, authorization, synchronization algorithms, trust store or dependencies.

### Final manual retest and acceptance decision

- **Web interface.** Both F5 and the Refresh button displayed the expected state on manual retest. The repeated conflict experiment succeeded. The original F5 failure remains unexplained. The out-of-order response reproduced in automation does not establish its cause.
- **Windows agent.** Despite the passing automated keyboard test, Ctrl+A, Ctrl+C, Ctrl+V and Ctrl+X still failed during manual use with the Russian keyboard layout. Shift+Insert worked for pasting. The generated events did not reproduce the remaining real-world failure. The author accepted this non-critical limitation and deferred further keyboard work until later interface improvements.
- **Armenian coverage.** The author was satisfied with the appearance of the Armenian interface and the wording examined. No actual Armenian keyboard layout was tested. The Armenian resources did not undergo an exhaustive linguistic review.

The procedures below record the planned checks. Only the results explicitly reported above are confirmed.

### Focused manual retest procedure

1. Restart the test launchers in the same isolated environment as the manual review. Verify port 18443 and the test share. Keep autostart off. Pause synchronization before editing fields.
2. Use disposable text, never an actual token, to check Ctrl+A, Ctrl+C, Ctrl+X, Ctrl+V and Shift+Insert in each entry under English, Russian and Armenian keyboard layouts. Paste copied text into a disposable field to check that the token field exports only masks. Discard edits without saving. Start the agent with the saved test profile and verify that shortcuts cannot edit disabled fields.
3. Create a fresh root-level test file, wait for a successful cycle, pause and make different edits locally and through the browser. Resume and wait for the next successful cycle. Test Refresh, F5 and Ctrl+Shift+R separately with a fresh file for each. Check both versions and their contents. Try two quick Refresh clicks as well.
4. If the discrepancy recurs, record the time of the successful cycle, current folder, response status and revision of `/api/state`, whether the response contains both names, cache indicators and sanitized console errors. Keep the browser's normal cache settings. Do not share cookies, request headers, tokens or raw network exports.

## Known limits and review scope

- Automated text and geometry assertions cannot establish visual quality, glyph coverage or linguistic correctness. The author's visual and wording review covers the Armenian UI elements examined. An exhaustive language review or independent review of the Armenian README has not been reported.
- Native system dialogs, browser validation prompts and third-party diagnostics may follow the operating system or browser language. Agent timestamps keep the existing numeric format. Runtime fallback cannot replace a trustworthy English base or human review of translation submissions.
- Preserve the original Russian audit and error vocabulary for compatibility. Changes to these entries require historical mapping and API review. The language selector is independent of the server console setting.
- No packaging, deployment, Stage 3 work, commit or push was performed.

## Original manual acceptance procedure

1. Use an isolated Windows test account or a fresh temporary `LOCALAPPDATA` in a dedicated PowerShell session. Start both test launchers from that same session. Follow the [Stage 2 test setup](STAGE_2_REPORT.md#manual) for administrator creation, certificate fingerprint verification and browser trust. Use only `start_test_server.bat`, `https://localhost:18443`, `start_test_agent.bat` and the separate `OfficeBridge-Test` tree. Stop on any unexpected address, profile or certificate. Keep Windows autostart off.
2. Run `python officebridge_i18n.py --check`. Confirm three languages and 253 keys. Open a clean Edge profile. With no saved selection, compare the initial language with the browser preference order. Check the Windows agent against the Windows UI preferences. Use a test environment with only unsupported preferences to check English fallback.
3. For each of **English**, **Русский** and **Հայերեն**, switch before sign-in, type partial credentials, switch again and confirm that the fields remain intact. Check the page title, accessible names, password hints and a failed sign-in. Sign in, reload and verify that the explicit choice survives and overrides automatic detection.
4. In Settings, issue a test token once. Keep it visible, type a draft user name and switch languages. Confirm that the token and draft stay unchanged and that switching produces no HTTP requests in Edge developer tools. Never record the token. Check Files, Recycle bin, Settings and Activity log in every language.
5. In the test agent, check the first-run token prompt. Change the language with unsaved edits to address, folder, interval and token. Reopen the agent without saving. Only the language should persist. Enter the test token and the verified test settings, save and start. Confirm that the saved-token hint appears on the next launch.
6. Create a test folder and file such as `Թեստ-Офис/report-{name}.txt`. Exchange data in both directions. Record names and SHA-256 with `Get-FileHash -Algorithm SHA256`. Pause, edit the same file differently on both sides, resume and verify both versions. Check recycle bin and restore messages with disposable files.
7. With the tree stable, change language during synchronization. Check continued operation, unchanged names and hashes, the same revision and no extra file actions. Confirm that the existing token still works. Pause and resume explicitly. Verify that changing one interface leaves the other interface's language unchanged.
8. Stop the test server with Ctrl+C. Observe retries, one log entry per consecutive identical error and translated status after a switch. Restart the same test server. Confirm recovery, one recovery entry, a successful timestamp and translated earlier entries. Restart both interfaces and verify saved preferences.
9. Inspect normal and increased Windows scaling, browser zoom, narrow windows, dialogs and buttons. Check Armenian glyphs, wrapping, keyboard access and truncation in both applications. Ask a fluent Armenian speaker to review the UI, README, transfer direction, conflict, token and deletion terminology. Record actual results separately, excluding secrets and user data. Close the test agent and stop the test server.
