# Translating OfficeBridge

OfficeBridge is an international open-source project of Magnetoring LLC (Armenia), licensed under the [Apache License 2.0](LICENSE). Use English for pull requests, code comments, identifiers and technical documentation. Use the target language for translated values.

## Add or update a translation

1. Fork the repository on GitHub, clone your fork and create a branch from current `main`.
2. Edit the appropriate file in `locales/`. For a new language, copy `locales/en.json` to a two- or three-letter lowercase language code such as `locales/fr.json`. Use a regular UTF-8 file without a BOM, links or comments.
3. Set `meta.code` to the filename stem and `meta.nativeName` to the language's own name, for example `Français`. Translate the values under `messages`. No source changes, registration list or dependencies are required.
4. Run the independent check below. Restart the local server and reload the browser, or restart the agent to discover the new language. Use the [isolated test setup](docs/STAGE_2_REPORT.md#manual) for UI checks.
5. Review the selector, sign-in, narrow windows, dialogs, file sizes, permissions, conflict messages, error recovery and log entries. Check glyphs and clipping at higher display scaling. Ask a fluent speaker to review terminology. Identify any checks still pending.
6. Commit only the translation changes to your branch with an English message. Push to your fork and open a GitHub Pull Request against OfficeBridge main. Include the language, test command and result, review status and any terminology questions. Never include personal data, tokens, certificates or operational settings.

## Standalone check

Run from the repository root with Python 3.12. This uses only the standard library and starts neither application nor the test suite.

```powershell
python officebridge_i18n.py --check
```

A zero exit status confirms structural validation. Fix any reported errors and repeat until the check passes. The English catalog defines the exact key set and placeholder counts. All three built-in languages must be present. The checker rejects malformed or duplicate keys, metadata mismatches, missing or extra strings, unsafe text and invalid placeholders. At runtime the applications skip unusable translations and substitute English for individual invalid or missing values. Seeing working English text does not prove a translation passed validation.

## Translation rules

- Keep all English keys unchanged. Use consistent terms for upload (to the server), download (to the computer), recycle bin, permanent deletion, shared folder, conflict and agent token. Preserve the difference between recoverable and irreversible actions.
- Keep each named placeholder, including repetitions. For example, `{old}` and `{new}` may change order. Use lowercase ASCII names with digits or underscores after the first letter. Avoid positional arguments, format directives, expressions and extra braces. Keep meaningful spaces, escaped line breaks, limits, units, key names such as Ctrl+C, URLs and product names.
- Use plain text only. Never include HTML, executable code, scripts, event handlers or template expressions. Parameters, paths and filenames are inserted once and must stay unchanged.
- Russian `audit.*`, `web.actor` and `error.*` values also serve historical records or legacy API clients. Coordinate changes to these strings with the maintainers before editing them.
- Keep translations concise enough for Tkinter and browser controls. Automated checks cannot assess meaning, keyboard accessibility or font coverage.
