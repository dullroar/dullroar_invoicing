# dullroar_invoicing

A small local invoicing app. The owner logs time for each client for each day. The app makes a PDF invoice for each client. Data is plain CSV and YAML files. DuckDB runs the queries. A Tkinter GUI and an `inv` command-line tool use one Python package.

## Contents

- [Set-up on a new laptop](#set-up-on-a-new-laptop)
- [Daily use](#daily-use)
- [Command reference](#command-reference)
- [Configuration reference](#configuration-reference)
- [Import history](#import-history)
- [Linux note](#linux-note)
- [Repository layout](#repository-layout)

## Set-up on a new laptop

The data is in one folder that a cloud client syncs (for example OneDrive or Google Drive). This guide calls that folder `<data_root>`. The app files are in `<data_root>/Invoicing/`.

1. Install `uv`. See the [uv installation guide](https://docs.astral.sh/uv/getting-started/installation/). `uv` installs Python 3.12 or later if the laptop does not have it.
2. Clone this repository. This guide calls the clone folder `<repo>`.
3. Install the dependencies:

   ```bash
   cd <repo>
   uv sync
   ```

4. Tell the app where the data is:

   ```bash
   uv run inv init --data-root <data_root>
   ```

   This command writes `settings.yaml` in the user configuration folder on this machine.
   It also creates any missing folders and files under `<data_root>/Invoicing/`.
   These include a `config.yaml` template and CSV files with headers, including
   the time file for the current year. It leaves existing data files intact.
5. On the first machine only: edit `<data_root>/Invoicing/config.yaml`. See [Configuration reference](#configuration-reference). Add the rates to `rates.csv`.
6. Do a check:

   ```bash
   uv run inv doctor
   ```

7. Make a desktop shortcut (see below).

### Make a desktop shortcut on Windows

1. Open the `<repo>` folder in File Explorer.
2. Right-click `Invoicing.cmd`. Select **Show more options**, then **Send to**, then **Desktop (create shortcut)**.
3. Optional: right-click the shortcut and select **Properties**. Set **Run** to **Minimized**. Then no console window shows at start-up.
4. Optional: rename the shortcut to `Invoicing`.

Double-click the shortcut to start the GUI. `Invoicing.cmd` runs `uv run --project <repo> inv-gui`. The `inv-gui` command starts the GUI without a Python console window.

### Make a launcher on Linux

`invoicing.sh` starts the GUI. It runs `uv run --project <repo> inv gui`. Make a desktop entry or a panel launcher whose command is the full path of `<repo>/invoicing.sh`.

### The data root on a machine

The app finds the data root in this order:

1. The environment variable `INVOICING_DATA_ROOT`.
2. `settings.yaml`, written by `inv init --data-root PATH`.
3. GUI only: a folder picker at the first start. The picker writes `settings.yaml`.

If the CLI finds no data root, it tells you to run `inv init --data-root PATH`.

## Daily use

### GUI

Start the GUI with the desktop shortcut, or with `uv run inv gui`.

1. Select the client. The app remembers the last client.
2. Set the date. The default is today. The `+` and `-` keys change the date by one day.
3. Type the hours.
4. Type the text in one or more category boxes.
5. Press Enter. The entry shows in the list of unbilled entries.

Other operations:

- Double-click an entry to edit it. Press the Delete key to remove it.
- **Invoice…** opens the invoice dialog. The app proposes the period, the number and the date. Select **Preview** to see the PDF. Select **Finalize** to save the PDF in the folder of the client.
- **Invoices** shows all invoices. There you can open a PDF, mark an invoice as sent or paid, or void an invoice.
- **Open folder** opens the PDF folder of the client.

At start-up, the GUI takes a lock, does the quick checks and makes a backup if the newest backup is older than 7 days. A yellow banner shows the warnings.

### CLI

Run each command as `uv run inv ...` from the `<repo>` folder. The examples use the client key `acme`. Use a key from your `config.yaml`.

```bash
# Log 2.5 hours for today, with two categories.
uv run inv add acme 2.5 -c Meetings "Data strategy" -c Analyses "Load test"

# Log 1 hour 30 minutes for yesterday, with plain text.
uv run inv add acme 1:30 "Meetings: Weekly status." --date yesterday

# Show the unbilled entries of one client. Show all entries of one period.
uv run inv list acme
uv run inv list acme --all --from 2026-11-01 --to 2026-11-30

# Change or remove an entry. The ID is in the output of `inv list`.
uv run inv edit a2b3c4d5 --hours 3
uv run inv rm a2b3c4d5 --yes

# Print the draft summary of the next invoice. Then preview it. Then finalize it.
uv run inv invoice acme
uv run inv invoice acme --preview
uv run inv invoice acme --finalize

# Show the invoices. Record the sent date and the paid date.
uv run inv invoices acme --unpaid
uv run inv sent 12 --client acme --date today
uv run inv paid 12 --client acme --date 12/15

# Run a saved query. Open a DuckDB shell on the data.
uv run inv sql --list
uv run inv sql unbilled
uv run inv shell

# Do the health checks. Make a backup.
uv run inv doctor
uv run inv backup
```

## Command reference

```text
inv init --data-root PATH           write settings.yaml; create the Invoicing/ skeleton if missing
inv add CLIENT HOURS [TEXT] [-c CATEGORY TEXT]... [--date D]
inv list [CLIENT] [--all] [--from D] [--to D]       unbilled by default
inv edit ID [--date D] [--hours H] [--text TEXT] [-c CATEGORY TEXT]...
inv rm ID [--yes]                                   refused if the entry is billed
inv invoice CLIENT [--start D] [--end D] [--date D] [--number N] [--preview | --finalize]
                                                    no flag = print the draft summary
inv invoices [CLIENT] [--unpaid]
inv sent NUMBER|INVOICE_ID [--client C] [--date D]
inv paid NUMBER|INVOICE_ID [--client C] [--date D]
inv void NUMBER|INVOICE_ID [--client C] --yes
inv sql NAME | inv sql --list
inv shell
inv import pdfs|sheets|report|move-agency ...
inv doctor [--merge-conflicts]
inv backup
inv gui
```

- A date (`D`) can be `YYYY-MM-DD`, `M/D`, `M/D/YYYY`, `today`, `yesterday` or `-N` (N days ago).
- Hours (`H`, `HOURS`) can be `2.5`, `2:30` or `2h30`.
- `inv sent`, `inv paid` and `inv void` need `--client` when two clients use the same invoice number.
- `inv void` makes the entries of the invoice unbilled again.
- `inv doctor --merge-conflicts` merges the conflict copies that a sync client made.
- `inv backup` zips `config.yaml` and all CSV files into `<data_root>/Invoicing/backups/`. The app keeps the newest 20 backups.
- Use one writer at a time. The GUI takes a lock. CLI commands that change
  time entries or invoices check for a recent lock but do not take one.
  They ignore locks at least 12 hours old. Wait for sync to finish before
  switching machines. Use `--force` only after you confirm the other instance has stopped.
- The exit code is not zero when a command fails. Each message is one line.
- `uv run inv COMMAND --help` shows the options of a command.

## Configuration reference

The configuration is `<data_root>/Invoicing/config.yaml`. Personal details are only in this file. Do not put them in this repository.

```yaml
me:
  name: "<full name>"
  address_lines: ["<street>", "<city, ST zip>"]
  phone: "<phone>"
  email: "<email>"
  tax_id_note: "Tax ID: on file"

categories:              # order = output order; names are always written plural
  - name: Meetings
    aliases: [Meeting]
  - name: Discussions
    aliases: [Discussion]
  - name: Analyses
    aliases: [Analysis]

clients:
  acme:                             # the client key that the CLI uses
    name: "<client name>"
    active: true
    cadence: monthly                # monthly | pay_periods
    layout: direct                  # direct | agency
    pdf_folder: "<client folder>"   # a folder in <data_root>
    file_label: "ACME"              # -> "2026-12-01 - ACME Invoice.pdf"
    number_start: 1                 # used only when no numbered invoice exists yet
    for_line: "Project work for <client name> for month of {period_month}."
  beta:
    name: "<client name>"
    active: true
    cadence: pay_periods
    layout: agency
    pdf_folder: "<client folder>"
    file_label: "BETA"
    number_start: 1
    for_line: "<role> functions for <client name>"
    bill_to:
      name: "<agency name>"
      address_lines: ["<street>", "<city, ST zip>"]
```

| Key | Meaning |
| --- | --- |
| `me:` | The sender block of each invoice. `phone`, `email` and `tax_id_note` are optional. |
| `categories:` | The category boxes of the GUI and the `-c` names of the CLI. The order is the output order. An alias is a second name that the app accepts for a category. |
| `clients:` | One block for each client. The block name is the client key. |
| `name` | The client name on the invoice. |
| `active` | `true` or `false`. The GUI shows only active clients. |
| `cadence` | `monthly`: one invoice for each month. `pay_periods`: one invoice for each period in `pay_periods.csv`. |
| `layout` | `direct`: the invoice goes to the client. `agency`: the invoice goes to an agency, and `bill_to` is necessary. |
| `pdf_folder` | The folder of the client in `<data_root>`. The app writes the PDF in a year subfolder, for example `<data_root>/<client folder>/2026/`. |
| `file_label` | The label in the PDF file name. |
| `number_start` | The first invoice number. The app uses it only when the client has no numbered invoice. |
| `for_line` | The "For" line of the invoice. The permitted placeholders are `{period_month}`, `{period_start}` and `{period_end}`. |
| `bill_to` | The name and the address lines of the agency. Only for the `agency` layout. |

Rules:

- An unknown key is an error. The message names the key.
- Category names are unique. Aliases are unique in all categories. Upper case and lower case are equal.
- The hourly rates are not in `config.yaml`. They are in `<data_root>/Invoicing/rates.csv`.

`inv doctor` tells you if the configuration is not valid.

## Import history

These commands import old invoices and old time records. Each import is safe to run again: a second run adds no duplicates. Do a dry run first.

```text
inv import pdfs [--client KEY] [--dry-run] [--accept-warnings] [--seed-rates] PATH...
inv import sheets --client KEY [--dry-run] CSVFILE
inv import report
inv import move-agency [--dry-run] [--yes]
```

- `inv import pdfs` reads invoice PDFs. `PATH` is a file or a folder. With no `PATH`, the command reads the `pdf_folder` of each client in `<data_root>`. The command makes one invoice record and the time entries for each PDF. An invoice whose totals do not agree goes to "Needs review" in the report. The command does not import it unless you give `--accept-warnings`. `--seed-rates` writes the rates that the PDFs show into `rates.csv`. It does not change a rate that exists.
- `inv import sheets` reads a CSV export of one spreadsheet tab (columns `Date, Description, Hours, Amount, Month`). It imports only the rows that are later than the last imported invoice of the client. These rows become unbilled time.
- `inv import report` prints the last import report again. The report is `<data_root>/Invoicing/import-report.md`.
- `inv import move-agency` is a one-time command. It needs exactly one client with `layout: agency`. It reads that client's folder and file label from `config.yaml`. It moves matching invoice PDFs from the folder root into year subfolders. `--dry-run` lists the files and their targets. Without `--dry-run`, the command needs `--yes`. It does not move a file that is not an invoice.

## Linux note

OneDrive and Google Drive have no official Linux client. To sync `<data_root>` on Linux, use one of these tools:

- `rclone`: it can sync or mount OneDrive and Google Drive.
- The open-source `onedrive` client: it syncs a OneDrive folder.

Let the sync complete before you start the app, and after you close it. If a sync tool makes a conflict copy, `inv doctor` reports it.

The GUI needs Tk. If `inv gui` reports that Python has no Tk, install the Tk package of your distribution.

## Repository layout

| Path | Purpose |
| --- | --- |
| `src/dullroar_invoicing/` | The Python package. The CLI and the GUI call it. |
| `sql/` | The DuckDB views and the saved queries of `inv sql`. |
| `fonts/` | The fonts of the PDF invoices. |
| `sample-data/` | Fake data for tests and demonstrations. |
| `tests/` | The tests. |
| `Invoicing.cmd`, `invoicing.sh` | The launchers for Windows and Linux. |
| [AGENTS.md](./AGENTS.md) | Rules for agents. `CLAUDE.md` points to it. |
| [docs/](./docs/README.md) | Documents for humans. |
| [memory/](./memory/AGENTS.md) | Facts for agents. One file for each fact. |
| [plans/](./plans/AGENTS.md) | Work plans, run by agents. |
| [scripts/](./scripts/AGENTS.md) | Scripts for agents and CI. |
| `Dockerfile` | Ubuntu environment for the project. |

## Checks

```bash
uv run pytest -q                   # run the tests
uv run ruff check                  # run the linter
python3 scripts/build_indexes.py   # rebuild the generated indexes
python3 scripts/check_context.py   # run all context checks
```

## Acknowledgement

Some ideas here were taken from [Ponytail](https://github.com/DietrichGebert/ponytail) with great gratitude.

## License

Proprietary. All rights reserved. See [LICENSE](./LICENSE).
