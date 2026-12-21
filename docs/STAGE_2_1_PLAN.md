# OfficeBridge v0.1 — Stage 2.1 technical plan: Multilingual Support

Project author — Vagan Sarukhanov

Company — Magnetoring LLC (Armenia)

Email — vagan@magnetoring.am

**Status:** Approved for implementation, including the additive API fields and public resource endpoint.

**Baseline:** `e73dde80854b1f7324e05de4b1079b834d0ff994` · [Specification 1.2, Sections 4.1 and 9](SPECIFICATION.md) · [Development plan](DEVELOPMENT_PLAN.md) · [Project rules](../AGENTS.md).

## 1. Scope and file inventory

Use a single set of translations for the existing FastAPI server, browser and Tkinter agent. Use Python's standard library, browser APIs and the existing test stack. Preserve the current layout except for language selectors and adjustments needed to fit translated text.

| Existing files | Planned work |
|---|---|
| `server/app.py`, `server/store.py` | Serve validated public resources, identify errors and audit actions, and preserve legacy responses and records. |
| `server/__main__.py`, `server/migrate.py`, `server/objects.py` | Localize setup prompts, startup, shutdown, migration and storage diagnostics. Leave storage and migration logic intact. |
| `web/index.html`, `web/app.js`, `web/style.css` | Add the selector and translation bindings. Cover titles, buttons, forms, placeholders, accessibility labels, dialogs, file sizes, dates, status, errors and logs. Allow text to wrap. |
| `agent/desktop.py`, `agent/office_sync.py`, `agent/windows.py` | Handle selection and preferences, GUI bindings, status, error and event identifiers, and Windows-specific prompts. Preserve the worker and file operations. |
| `start_server.bat`, `start_agent.bat`, `start_test_server.bat`, `start_test_agent.bat` | Localize launcher messages where the runtime is available. Preserve profile isolation, paths, port settings and startup behavior. Use minimal English diagnostics if Python or the resource loader cannot start. |
| `tests/test_agent.py`, `tests/test_launcher.py`, `tests/test_server.py`, `tests/test_shutdown.py`, `tests/test_web.py` | Make language-sensitive assertions explicit. Retain all existing scenarios and Unicode file-name cases. |
| `web/sha256.js`, `tests/test_storage.py` and the files above | Translate remaining Russian comments and docstrings. Keep hashing code and intentional non-English test data intact. Review all tracked sources for missed comments. |
| `README.md` | Update status, language selection, fallback and translator guidance. Link all README editions. |

**New files at implementation time:** `locales/en.json`, `locales/ru.json`, `locales/hy.json`, one shared Python helper (`officebridge_i18n.py`), `tests/test_locales.py`, `README.ru.md`, `README.hy.md` and `CONTRIBUTING.md`. Keep the small browser translation helper in `web/app.js`. No new dependency, database migration or packaging configuration is planned.

## 2. One catalog and two consumers

Each UTF-8 JSON file contains a `meta` object with `code` and `nativeName`, and a flat `messages` object. The initial choices are **English**, **Русский** and **Հայերեն**. Use stable English keys such as `web.files.upload`, `error.folder_unavailable` and `audit.rename`. A shared template such as `sync.uploaded` may contain a named parameter `{name}`. Never derive keys from display text.

- **Python:** the shared helper discovers regular `locales/*.json` files relative to the installed module, validates them and builds a read-only registry at startup. Both server and agent load the same files locally. The agent must work offline. Support both package imports in tests and direct launch of `agent/desktop.py` from BAT or the Windows Run key. Resolve the trusted project or bundle root from the module location, independent of the working directory.
- **Browser:** provide one read-only, same-origin `GET /locales` response containing validated language metadata and message maps. This lets the sign-in page discover languages without credentials or a hard-coded list. Return only public translation data. Keep the existing web asset allowlist, HTTPS, CSP and no-store policy. No caller-supplied filesystem paths or arbitrary directory listing. Fetch once at page startup and switch locally. Retry transient loading failures without resubmitting writes.
- **Adding a language:** copy `en.json` to a new language-code filename, set the matching code and native name, translate, validate and restart the relevant process or reload the page after server restart. No code change or manually maintained language list. For Stage 3.1, include the entire directory as PyInstaller data and copy it read-only into the Docker image alongside the helper. Rebuild packaged artifacts when bundled translations change.

## 3. Selection, rendering and compatibility

**Web.** Make the selector available before and after sign-in. Persist only the language code in origin-scoped `localStorage`. If storage is unavailable, keep the choice in memory. With no saved preference, match the browser's preferred languages by primary language, then fall back to `en`. An explicit choice takes priority. Update `document.documentElement.lang`, the page title, visible text and accessible names without reloading. Use `Intl` for presentation instead of the current fixed `ru-RU` date formatting. Preserve the current tab, folder, inputs and one-time token display. The current `render()` clears the token field, so separate text updates from that side effect. Do not retain tokens in browser language preferences.

**Windows.** Use a read-only Tkinter selector. Add an optional `language` field to the existing profile's `settings.json`. Use the Windows user's preferred language if absent, falling back to English. Write only the language into the persisted profile, ignoring unsaved form edits. Persist a change atomically while preserving all other fields, including the DPAPI-protected secret. Update the existing settings save path so it retains the preference. Allow selection before token entry and during synchronization. Only the Tk main thread updates widgets. Do not restart the worker or trigger a transfer when switching. Keep test and live preferences separate.

**Messages and diagnostics.** Pass a stable identifier and named values through the existing worker queue. Translate at display time and keep the bounded log's structured entries so visible history can be redrawn. Deduplicate errors by identifier and relevant parameters. Preserve retry timing and recovery notifications. Give server console messages an English default and an optional process-local language choice. Do not change process-wide language in response to a web user. Keep secrets out of parameters and logs.

| Boundary | Compatibility decision and rationale |
|---|---|
| API errors | Preserve routes, HTTP status codes, the existing `detail` type and legacy text for old clients. Include additive `message_id` and safe `params` for application errors, including middleware errors. This avoids parsing translated prose. Keep framework validation payloads intact. Use a localized status-based fallback for old servers or unknown IDs. |
| Server audit log | SQLite `events.action` currently holds Russian labels. Store stable IDs for new actions in the same TEXT column. Map known historical labels to IDs on read, leaving old rows intact. Preserve the legacy `action` response and add `action_id` for updated clients. Keep `actor`, `target` and timestamps intact. Render the agent marker as a label and unknown historical actions as escaped plain text. Keep existing access checks and retention. |
| File and synchronization state | Do not translate names, user paths, hashes, revisions, roles, protocol values or stored identifiers. Preserve the existing literal `.officebridge\Корзина` path and `конфликт` filename marker, including retry matching. Translate only the surrounding UI. No changes to `state.json`, account data, token protection, authorization, transfers, conflict resolution or deletion rules. |

The resource route and optional response fields are approved. They require no new application privileges. Any change to protected algorithms or an incompatible API change requires separate author approval.

## 4. Validation and safe fallback

1. Treat English as the canonical key and placeholder set. Validate strict UTF-8, JSON syntax, duplicate keys, schema, filename/code agreement, unique codes, nonempty native names, English key syntax and string values. Reject links, paths outside `locales/` and unsafe object keys.
2. Allow only simple named placeholders such as `{name}`. Check each translation's placeholder names and counts against English, allowing reordered words. Reject malformed braces, expressions, attribute access, indexing and format directives. Use single-pass substitution in both runtimes. Never reinterpret inserted values.
3. Accept plain text only. Reject markup, script payloads and event-handler constructs in resources. Never execute resource values or insert them as HTML. Use DOM text properties, safe attributes and Tk text bindings. Treat filenames and other user values as opaque data.
4. Fail automated validation for invalid files, missing or extra keys and parameter mismatches. At runtime, ignore unusable catalogs and fall back per message to English when a translation is missing or invalid. Fall back to English for an unavailable saved language. If the English base itself is unusable, report a minimal safe English startup error. Never present incomplete output as a successful validation.

## 5. Delivery and acceptance checks

Run `python officebridge_i18n.py --check` independently of application startup. Strict checks must fail on incomplete translations even when runtime fallback works. Verify both cross-version directions over isolated HTTPS with the baseline extracted from Git. Preserve all 62 regression scenarios and test switching with pending edits and active synchronization. Add no dependencies.

1. **Inventory and resources.** Map each existing string to a key, create the three catalogs, implement discovery and validation, then test them before connecting the interfaces. Test a valid fourth language in a temporary directory, malformed JSON, duplicate keys, missing English, unsafe content, invalid parameters and fallback. Compare Python and JavaScript formatting on identical values.
2. **Server and web.** Test the public resource response, pre-login selection, switching and persistence across reloads, missing storage, offline recovery, existing error payloads, old and new audit entries and authorization boundaries. Exercise Edge with Playwright for all three languages. Verify that changing language neither clears form data nor repeats a write.
3. **Agent and regression.** Test Tkinter switching, restart, older profiles with and without a secret, offline operation, localized errors, deduplication and recovery. Keep the [62 previously passing tests](STAGE_2_REPORT.md) as the regression baseline. Run existing Russian text assertions explicitly in Russian or by stable identifier with equivalent text coverage. Preserve all security, migration, BAT, transfer, conflict and SHA-256 checks. Run `python -m pytest -q -p no:cacheprovider` in the project virtual environment, `node --check web/app.js` and `python -m pip check`. Record baseline and new results separately.
4. **Manual review.** On isolated test data, switch languages in Tkinter and Edge, restart both and verify the saved choices. Inspect Armenian glyphs for missing characters, clipping, wrapping and readability at normal and increased Windows scaling and browser zoom. Check narrow windows, dialogs, buttons, errors, dates and log entries. Have an Armenian-speaking reviewer verify terminology and meaning. Compare the tree, file names, conflict copies and hashes before and after switching, including mixed-script names. Verify no file operation or revision change was caused by switching.
5. **Documentation and review.** Cross-link English, Russian and Armenian READMEs using native language names. Keep setup, security and troubleshooting instructions consistent. Write English `CONTRIBUTING.md` covering GitHub Fork → branch → translation → local checks → Pull Request, with key, placeholder, terminology and safe-text rules. Review attribution, dates and English comments without altering third-party notices. Report results and limitations to the author and architect and await acceptance before Stage 3.

Use only isolated profiles, synthetic data and local HTTPS for implementation tests. No production data, VPS access, installer builds, deployment, commit or push are part of Stage 2.1.
