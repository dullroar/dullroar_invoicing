# Public source audit

Audit date: 2026-12-08.

The public repository starts with one v0.1 commit. The previous private Git
history, pull requests and Actions output are not part of this repository.

The audit covered the tracked source, hidden files, configuration template,
sample data, test fixtures and bundled binaries. The original remote branches
and pull-request refs were also scanned before the public snapshot was made.

The publication snapshot excludes internal implementation plans and operator
records. Client names, folder names, project references and copied work notes
were replaced with fictional examples. Sample rates, amounts and pay dates
were changed. See [the sample data note](../sample-data/README.md).

The folder migration command is `inv import move-agency`. It reads the folder
and file label from the external configuration. It needs exactly one agency
client and refuses an ambiguous configuration. Existing configuration files
are not rewritten.

Checks used for publication:

- Gitleaks 8.30.1, with its default rules and full redaction.
- The repository secret guard, on tracked files and Git history.
- Manual checks for client identifiers, work notes, addresses, contact details,
  private paths and financial examples.
- SHA-256 comparison of both bundled fonts with the installed DejaVu fonts.
- The full pytest suite, Ruff checks and repository context checks.

No credentials or real client records were found in the final snapshot. These
checks describe this publication snapshot. Keep real configuration and data
outside the repository, and run the checks before later commits.
