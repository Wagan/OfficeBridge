# OfficeBridge development rules

OfficeBridge is an international open-source project of Magnetoring LLC (Armenia).

## License

OfficeBridge is licensed under the [Apache License, Version 2.0](LICENSE). Keep the official license text in the root `LICENSE` file unchanged. Do not insert a project header or replace the placeholders in its appendix.

Check license compatibility when adding or updating dependencies. Before publishing installers, executables or container images, review the components actually included. Supply the project license and retain all required third-party licenses, copyright notices and attributions. Follow any applicable source availability requirements. For example, if a distribution includes MPL-2.0-covered files from `certifi`, tell recipients how to obtain the corresponding source under the MPL.

## Authorship standard

Every new OfficeBridge source file written for this project, including tests and launch scripts, must include the following three lines in its header.

```text
Author: Vagan Sarukhanov
Company: Magnetoring LLC (Armenia)
Email: vagan@magnetoring.am
```

Use the comment syntax of the file format. Immediately after this block, record the actual creation date as `Date: DD.MM.YYYY`. Preserve existing dates and mandatory opening directives. Do not insert headers into formats that do not support comments, including JSON.

Use the same attribution in metadata and accompanying materials for OfficeBridge installers, executables and releases. Leave third-party libraries, licenses and attribution notices unchanged.

## Language policy

English is the official language of the public GitHub repository. Write documentation, technical reports, source comments, commit messages, release descriptions and contributor instructions in English. Use English names for code identifiers and language resource keys.

Keep `README.md` in English. Stage 2.1 will add `README.ru.md` and `README.hy.md` with reciprocal language links and translate existing source comments into English. These localized READMEs and application translations are intentional exceptions to the repository language policy.

Keep user-facing content multilingual. From Stage 2.1, use stable language-independent message identifiers and UTF-8 JSON files in the shared `locales/` directory. English (`en`) is the base and fallback language. Russian (`ru`) and Armenian (`hy`) are required. Automatically discover translations and validate JSON, keys and formatting parameters. A translator must be able to add a language without changing code. Prepare English translator instructions in `CONTRIBUTING.md` during Stage 2.1, covering GitHub forks and pull requests.

Display each language name in its own language. Changing the interface language must preserve user file and directory names. Treat translations as data. Reject executable code and unsafe HTML markup in language resources.

Communicate with the project author in Russian. Discuss technical decisions and provide terminal summaries in Russian.

## Sources of requirements

Read [README.md](README.md) and [docs/SPECIFICATION.md, revision 1.2](docs/SPECIFICATION.md) before starting work. Consult the [development plan](docs/DEVELOPMENT_PLAN.md) for the agreed sequence. Ask the author to resolve conflicting or incomplete requirements. Do not change the agreed specification or architecture independently.

## Workflow

- Work on one approved stage at a time, starting with v0.1. Do not implement later stages or versions without approval. Keep the architecture compact and justify any additional complexity.
- The author authorizes work and confirms transitions. The architect reviews technical decisions and results with the author. Codex implements the approved scope, checks the results and reports back. A roadmap entry alone does not authorize implementation.
- Group logically related operations into one engineering task. Check Git status, existing files and tests before editing. Outline the plan and complete the approved task without requesting intermediate approval for routine steps.
- Use documented APIs and supported libraries. Justify every new dependency.
- Preserve other contributors' changes and avoid destructive commands.
- Only Codex performs project commits and pushes. The author may authorize both together in one task with an agreed English commit message. Perform only the operations explicitly authorized. Stage approval alone does not authorize either operation.
- Do not perform tests that require signing out, switching Windows users, interrupting the author's active ChatGPT or Codex sessions, or otherwise disrupting the working desktop session. Prefer automated and isolated tests. If a disruptive test is indispensable, discuss alternatives and obtain explicit approval in advance.
- Match testing to the risks of the change. Run relevant automated tests after implementation. Repeat a successful check only for a concrete reason, such as a change that could invalidate its result. Preserve all required safeguards for operational data.
- Report commands, results, changed files and remaining limitations. Distinguish verified results from assumptions. Record noncritical findings without delaying development or release.
- Save lengthy reports in files. Limit terminal output to a brief Russian summary of at most ten lines.
- Update the README whenever installation or launch procedures change.

## Security

- The repository is public. Keep secrets, actual infrastructure addresses, user data and operational configurations out of it. Use anonymized examples and synthetic test data.
- Check authorization for every operation, isolation of users and agents, safe path and file handling, limits and synchronization conflicts.
- Keep TLS verification enabled. Do not implement arbitrary remote command execution, network tunnels or access outside the approved folders and printers.
- Never expose secrets in logs or reports. Before committing, inspect changes for accidentally included secrets.

## Deployment and updates

Develop and test locally first. Obtain separate authorization from the author before accessing the production VPS, installing software or changing network services. Agree on backups, compatibility checks for existing services and a rollback procedure before deployment.

Stage 3.1 separates development from operation. Keep programs separate from data and settings. Verify package authenticity, integrity and API compatibility before updating. Back up data before migration and test rollback to a compatible release. Updates may be started manually in v0.1.

Obtain the author's confirmation before expanding the agreed scope or moving to a new stage. Production access, software installation, network service changes and release publication require explicit authorization.
