"""Command-line entry point `inv`.

Every command of spec 11.1 is a subcommand. A handler that is not built yet
prints a message to stderr and returns exit code 2. Later steps replace the
handlers. They must not change the argument definitions.
"""

from __future__ import annotations

import argparse
import os
import re
import socket
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation

_DATE_FORMS = "YYYY-MM-DD, M/D, M/D/YYYY, today, yesterday or -N"
_HOURS_FORMS = "2.5, 2:30 or 2h30"


def parse_date(text: str, today: date) -> date:
    """Parse a date input. `today` is injected so the result is repeatable."""
    value = text.strip().lower()
    try:
        if value == "today":
            return today
        if value == "yesterday":
            return today - timedelta(days=1)
        if re.fullmatch(r"-\d+", value):
            return today - timedelta(days=int(value[1:]))
        if re.fullmatch(r"\d{4}-\d{1,2}-\d{1,2}", value):
            year, month, day = (int(p) for p in value.split("-"))
            return date(year, month, day)
        match = re.fullmatch(r"(\d{1,2})/(\d{1,2})(?:/(\d{4}))?", value)
        if match:
            month, day = int(match.group(1)), int(match.group(2))
            year = int(match.group(3)) if match.group(3) else today.year
            return date(year, month, day)
    except (ValueError, OverflowError):
        raise ValueError(f"Not a valid date: '{text}'. Use {_DATE_FORMS}.") from None
    raise ValueError(f"Not a valid date: '{text}'. Use {_DATE_FORMS}.")


def parse_hours(text: str) -> Decimal:
    """Parse an hours input into a Decimal."""
    value = text.strip().lower()
    bad = ValueError(f"Not a valid number of hours: '{text}'. Use {_HOURS_FORMS}.")
    match = re.fullmatch(r"(\d+):(\d{1,2})", value) or re.fullmatch(r"(\d+)h(\d{1,2})", value)
    if match:
        hours, minutes = int(match.group(1)), int(match.group(2))
        if minutes >= 60:
            raise bad
        return Decimal(hours) + Decimal(minutes) / Decimal(60)
    if re.fullmatch(r"\d+(\.\d+)?|\.\d+", value):
        try:
            return Decimal(value)
        except InvalidOperation:
            raise bad from None
    raise bad


def _add_category(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "-c",
        "--category",
        dest="categories",
        nargs=2,
        action="append",
        metavar=("CATEGORY", "TEXT"),
        default=[],
        help="category and text (can repeat)",
    )


def _not_implemented(command: str) -> Callable[[argparse.Namespace], int]:
    def handler(args: argparse.Namespace) -> int:
        print(f"inv {command}: not implemented yet", file=sys.stderr)
        return 2

    return handler


def _init(args: argparse.Namespace) -> int:
    from dullroar_invoicing import settings

    try:
        settings_file = settings.write_settings(args.data_root)
        data_root = settings.read_settings()["data_root"]
        created = settings.init_skeleton(data_root)
    except (OSError, settings.SettingsError) as exc:
        print(f"inv init: {exc}", file=sys.stderr)
        return 1
    print(f"Wrote {settings_file} (data root: {data_root})")
    for path in created:
        print(f"Created {path}")
    if not created:
        print("The Invoicing/ skeleton exists. Nothing was created.")
    return 0


def _sql(args: argparse.Namespace) -> int:
    from dullroar_invoicing import db, settings, store

    try:
        if args.list:
            for name in db.list_queries():
                print(name)
            return 0
        if not args.name:
            print("inv sql: give the name of a saved query, or use --list.", file=sys.stderr)
            return 1
        db.read_query(args.name)  # An unknown name is an error before the data is read.
        con = db.connect(settings.resolve_data_root())
        try:
            db.run_query(con, args.name)
        finally:
            con.close()
    except (OSError, db.DbError, settings.SettingsError, store.StoreError) as exc:
        print(f"inv sql: {exc}", file=sys.stderr)
        return 1
    return 0


def _shell(args: argparse.Namespace) -> int:
    from dullroar_invoicing import db, settings, store

    try:
        con = db.connect(settings.resolve_data_root())
    except (OSError, db.DbError, settings.SettingsError, store.StoreError) as exc:
        print(f"inv shell: {exc}", file=sys.stderr)
        return 1
    try:
        db.run_shell(con)
    finally:
        con.close()
    return 0


def _lock_warning(invoicing_dir: object) -> str:
    """Return a warning if a different app instance holds a recent lock. Else return ""."""
    from dullroar_invoicing import store

    holder = store.read_lock(invoicing_dir)
    if holder is None:
        return ""
    if holder.host == socket.gethostname():
        if holder.pid == os.getpid() or not store.pid_is_alive(holder.pid):
            return ""
    if datetime.now(UTC) - holder.started >= store.LOCK_MAX_AGE:
        return ""
    since = holder.started.strftime("%Y-%m-%d %H:%M UTC")
    return f"Invoicing is open on {holder.host} since {since}."


def _lock_allows(command: str, args: argparse.Namespace, data_root: object) -> bool:
    """Apply the lock rule of spec 6.1 for the CLI. Return False if the command must stop.

    A read-only command prints the warning and continues. A write command
    needs `--force`.
    """
    from dullroar_invoicing import timeentries

    warning = _lock_warning(timeentries.invoicing_dir(data_root))
    if not warning:
        return True
    if _is_write(command, args) and not getattr(args, "force", False):
        print(f"inv {command}: {warning} Use --force to write anyway.", file=sys.stderr)
        return False
    print(f"Warning: {warning}", file=sys.stderr)
    return True


def _today(args: argparse.Namespace) -> date:
    return getattr(args, "today", None) or date.today()


def _entry_line(entry: object, *, with_invoice: bool = False) -> str:
    from dullroar_invoicing import timeentries

    parts = [
        entry.id,
        entry.date.isoformat(),
        f"{entry.client:<8}",
        f"{timeentries.format_hours(entry.hours):>6}",
    ]
    if with_invoice:
        parts.append(f"{entry.invoice_id or '-':<8}")
    parts.append(entry.description)
    return "  ".join(parts).rstrip()


def _add(args: argparse.Namespace, data_root: object) -> int:
    from dullroar_invoicing import timeentries

    today = _today(args)
    day = parse_date(args.date, today) if args.date else today
    hours = parse_hours(args.hours)
    entry = timeentries.add_entry(data_root, args.client, day, hours, args.text, args.categories)
    print(f"Added  {_entry_line(entry)}")
    return 0


def _list(args: argparse.Namespace, data_root: object) -> int:
    from dullroar_invoicing import timeentries

    today = _today(args)
    entries = timeentries.list_entries(
        data_root,
        args.client,
        include_billed=args.all,
        start=parse_date(args.from_date, today) if args.from_date else None,
        end=parse_date(args.to_date, today) if args.to_date else None,
    )
    if not entries:
        print("No entries.")
        return 0
    for entry in entries:
        print(_entry_line(entry, with_invoice=args.all))
    total = sum((entry.hours for entry in entries), Decimal(0))
    print(f"Entries: {len(entries)}. Hours: {timeentries.format_hours(total)}.")
    return 0


def _edit(args: argparse.Namespace, data_root: object) -> int:
    from dullroar_invoicing import timeentries

    if args.date is None and args.hours is None and args.text is None and not args.categories:
        print("inv edit: give --date, --hours, --text or -c.", file=sys.stderr)
        return 1
    entry = timeentries.edit_entry(
        data_root,
        args.id,
        day=parse_date(args.date, _today(args)) if args.date else None,
        hours=parse_hours(args.hours) if args.hours else None,
        text=args.text,
        sections=args.categories,
    )
    print(f"Changed  {_entry_line(entry)}")
    return 0


def _rm(args: argparse.Namespace, data_root: object) -> int:
    from dullroar_invoicing import timeentries

    entry = timeentries.get_entry(data_root, args.id)
    timeentries.require_unbilled(entry, "remove")
    if not args.yes:
        print(_entry_line(entry))
        try:
            answer = input("Remove this entry? [y/N] ")
        except EOFError:
            answer = ""
        if answer.strip().lower() not in ("y", "yes"):
            print("Nothing was removed.")
            return 0
    timeentries.remove_entry(data_root, entry.id)
    print(f"Removed  {_entry_line(entry)}")
    return 0


def _money(value: Decimal) -> str:
    from dullroar_invoicing import pdf

    return pdf.format_money(value)


def _config_and_client(data_root: object, key: str | None) -> object:
    """Return the config. An unknown client key is an error."""
    from dullroar_invoicing import invoicing, timeentries
    from dullroar_invoicing.config import load_config

    config = load_config(timeentries.invoicing_dir(data_root) / "config.yaml")
    if key is not None and key not in config.clients:
        known = ", ".join(config.clients)
        raise invoicing.InvoiceError(f"Unknown client '{key}'. The clients are: {known}.")
    return config


def _invoice(args: argparse.Namespace, data_root: object) -> int:
    from dullroar_invoicing import db, invoicing, openfile, periods, timeentries

    today = _today(args)
    invoice_date = parse_date(args.date, today) if args.date else today
    number = None
    if args.number is not None:
        if not re.fullmatch(r"\d+", args.number.strip()):
            raise ValueError(f"Not a valid invoice number: '{args.number}'. Use an integer.")
        number = int(args.number)
    config = _config_and_client(data_root, args.client)
    client = config.clients[args.client]

    start = parse_date(args.start, today) if args.start else None
    end = parse_date(args.end, today) if args.end else None
    pay_date = None
    if start is None or end is None:
        unbilled = [entry.date for entry in timeentries.list_entries(data_root, client.key)]
        pay_periods = ()
        if client.cadence == "pay_periods":
            pay_periods = periods.load_pay_periods(data_root)
        proposal = periods.propose_period(client, unbilled, invoice_date, pay_periods)
        if start is None and end is None:
            pay_date = proposal.expected_pay_date
        start = proposal.start if start is None else start
        end = proposal.end if end is None else end

    con = db.connect(data_root, today)
    try:
        draft = invoicing.build_draft(con, config, client, start, end, invoice_date, number)
    finally:
        con.close()

    if args.finalize:
        final = invoicing.finalize(data_root, config, draft)
        print(f"Saved {final.pdf_path}")
        print(
            f"Invoice {final.invoice_id}: {client.key} number {final.number}, "
            f"{timeentries.format_hours(final.hours)} hours, {_money(final.amount)}."
        )
        return 0
    if args.preview:
        path = invoicing.preview(draft, config, open_file=False)
        print(f"Preview: {path}")
        try:
            openfile.open_path(path)
        except OSError as exc:
            print(f"Warning: cannot open the viewer: {exc}", file=sys.stderr)
        return 0

    print(f"Draft invoice for {client.key} ({client.name})")
    print(f"Period: {draft.period_start.isoformat()} to {draft.period_end.isoformat()}")
    if pay_date is not None:
        print(f"Expected pay date: {pay_date.isoformat()}")
    print(f"Number: {draft.number}")
    print(f"Date: {draft.invoice_date.isoformat()}")
    print(f"Lines: {len(draft.lines)}")
    for line in draft.lines:
        day = line.date.isoformat()
        hours = timeentries.format_hours(line.hours)
        amount = _money(line.amount)
        print(f"  {day}  {hours:>6}  {amount:>10}  {line.description}")
    print(f"Hours: {timeentries.format_hours(draft.hours)}")
    print(f"Amount: {_money(draft.amount)}")
    print("Nothing was saved. Use --preview or --finalize.")
    return 0


def _invoice_line(invoice: object) -> str:
    from dullroar_invoicing import timeentries

    number = "-" if invoice.number is None else str(invoice.number)
    sent = invoice.sent_date.isoformat() if invoice.sent_date else "-"
    paid = invoice.paid_date.isoformat() if invoice.paid_date else "-"
    parts = [
        invoice.invoice_id,
        f"{invoice.client:<8}",
        f"{number:>4}",
        invoice.invoice_date.isoformat(),
        f"{invoice.period_start.isoformat()}..{invoice.period_end.isoformat()}",
        f"{timeentries.format_hours(invoice.hours):>7}",
        f"{_money(invoice.amount):>11}",
        f"sent {sent:<10}",
        f"paid {paid:<10}",
        invoice.status,
    ]
    return "  ".join(parts)


def _invoices(args: argparse.Namespace, data_root: object) -> int:
    from dullroar_invoicing import invoicing

    _config_and_client(data_root, args.client)
    found = invoicing.list_invoices(data_root, args.client, unpaid=args.unpaid)
    if not found:
        print("No invoices.")
        return 0
    for invoice in found:
        print(_invoice_line(invoice))
    total = sum((invoice.amount for invoice in found if invoice.status != "void"), Decimal(0))
    print(f"Invoices: {len(found)}. Amount (void not included): {_money(total)}.")
    return 0


def _pick_invoice(args: argparse.Namespace, data_root: object) -> object:
    from dullroar_invoicing import invoicing

    _config_and_client(data_root, args.client)
    return invoicing.find_invoice(data_root, args.number, args.client)


def _mark_command(column: str) -> Callable[[argparse.Namespace, object], int]:
    def action(args: argparse.Namespace, data_root: object) -> int:
        from dullroar_invoicing import invoicing

        today = _today(args)
        day = parse_date(args.date, today) if args.date else today
        invoice = _pick_invoice(args, data_root)
        mark = invoicing.mark_sent if column == "sent" else invoicing.mark_paid
        changed = mark(data_root, invoice.invoice_id, day)
        print(f"Marked {column} on {day.isoformat()}  {_invoice_line(changed)}")
        return 0

    return action


def _void(args: argparse.Namespace, data_root: object) -> int:
    from dullroar_invoicing import invoicing

    invoice = _pick_invoice(args, data_root)
    if not args.yes:
        number = "-" if invoice.number is None else str(invoice.number)
        raise invoicing.InvoiceError(
            f"To void the invoice '{invoice.invoice_id}' ({invoice.client}, number {number}), "
            "give --yes."
        )
    changed = invoicing.void(data_root, invoice.invoice_id)
    print(f"Void  {_invoice_line(changed)}")
    return 0


_WRITE_COMMANDS = ("add", "edit", "rm", "sent", "paid", "void")


def _is_write(command: str, args: argparse.Namespace) -> bool:
    """Return True if the command changes the data. `inv invoice` writes only with --finalize."""
    if command == "invoice":
        return bool(getattr(args, "finalize", False))
    return command in _WRITE_COMMANDS


def _time_command(
    command: str, action: Callable[[argparse.Namespace, object], int]
) -> Callable[[argparse.Namespace], int]:
    """Wrap a data action: find the data root, apply the lock rule, print errors."""

    def handler(args: argparse.Namespace) -> int:
        from dullroar_invoicing import db, invoicing, periods, settings, store, timeentries

        try:
            data_root = settings.resolve_data_root()
            if not _lock_allows(command, args, data_root):
                return 1
            return action(args, data_root)
        except (
            OSError,
            ValueError,  # Includes ConfigError and the errors of parse_date and parse_hours.
            db.DbError,
            invoicing.InvoiceError,
            periods.PeriodError,
            settings.SettingsError,
            store.StoreError,
            timeentries.TimeEntryError,
        ) as exc:
            print(f"inv {command}: {_one_line(exc)}", file=sys.stderr)
            return 1

    return handler


def _one_line(exc: Exception) -> str:
    return " ".join(str(exc).split())


def _doctor(args: argparse.Namespace) -> int:
    """Run the health checks. The exit code is 1 if a finding has the level error."""
    from dullroar_invoicing import doctor, settings

    try:
        data_root = settings.resolve_data_root()
    except settings.SettingsError:
        data_root = None
    today = _today(args)
    if args.merge_conflicts and not doctor.check_data_root(data_root):
        holder = doctor.lock_held_elsewhere(data_root)
        if holder is not None:
            print(
                f"inv doctor: Invoicing is open on {holder.host}. "
                "Close it there, then merge the conflict copies.",
                file=sys.stderr,
            )
            return 1
        results = doctor.merge_conflicts(data_root, today)
        for result in results:
            for line in result.lines():
                print(line)
        if not results:
            print("No conflict copies.")
    findings = doctor.run_checks(data_root, today)
    for finding in findings:
        print(f"{finding.level.upper():<7}  {finding.code}: {finding.text}")
    errors = sum(1 for finding in findings if finding.level == doctor.ERROR)
    if findings:
        print(f"Errors: {errors}. Warnings: {len(findings) - errors}.")
    else:
        print("No problems found.")
    return 1 if errors else 0


def _backup(args: argparse.Namespace, now: datetime | None = None) -> int:
    """Zip the config and the CSV files. Tests pass `now` so that the name is repeatable."""
    from dullroar_invoicing import backup, settings

    try:
        data_root = settings.resolve_data_root()
        path = backup.make_backup(data_root, now or datetime.now())
    except (OSError, backup.BackupError, settings.SettingsError) as exc:
        print(f"inv backup: {_one_line(exc)}", file=sys.stderr)
        return 1
    print(f"Saved {path}")
    return 0


def _import_options(kind: str, rest: Sequence[str]) -> argparse.Namespace:
    """Parse the arguments that follow `inv import KIND`."""
    texts = {
        "pdfs": "Import the invoice PDFs that are already sent.",
        "sheets": "Import the time that is not billed yet from a CSV export of a Sheets tab.",
        "report": "Print the last import report again.",
        "move-agency": "Move the agency invoice PDFs into year folders (one time).",
    }
    parser = argparse.ArgumentParser(prog=f"inv import {kind}", description=texts[kind])
    force_help = "write also when the app is open on a different computer"
    if kind == "move-agency":
        parser.add_argument("--dry-run", action="store_true", help="move no file")
        parser.add_argument("--yes", action="store_true", help="move the files")
        parser.add_argument("--force", action="store_true", help=force_help)
    if kind == "sheets":
        parser.add_argument("--client", metavar="KEY", required=True, help="the client of the tab")
        parser.add_argument("--dry-run", action="store_true", help="change no file")
        parser.add_argument("--force", action="store_true", help=force_help)
        parser.add_argument(
            "csvfile",
            metavar="CSVFILE",
            help="the export (columns Date, Description, Hours, Amount, Month)",
        )
    if kind == "pdfs":
        parser.add_argument("--client", metavar="KEY", help="the client of all the files")
        parser.add_argument("--dry-run", action="store_true", help="change no file")
        parser.add_argument(
            "--accept-warnings",
            action="store_true",
            help="import also the invoices that are under 'Needs review'",
        )
        parser.add_argument(
            "--seed-rates", action="store_true", help="add the proposed rows to rates.csv"
        )
        parser.add_argument("--force", action="store_true", help=force_help)
        parser.add_argument(
            "paths",
            nargs="*",
            metavar="PATH",
            help="a PDF file or a folder (default: the pdf_folder of each client)",
        )
    return parser.parse_args(rest)


def _move_agency(options: argparse.Namespace, data_root: object) -> int:
    """List the moves of `inv import move-agency`, or do them."""
    from dullroar_invoicing import importer

    if options.dry_run:
        moves = importer.plan_move_agency(data_root)
    else:
        moves = importer.move_agency(data_root)
    verb = "Would move" if options.dry_run else "Moved"
    count = 0
    for move in moves:
        if move.blocked:
            print(f"Not moved  {move.source}: {move.blocked}")
        else:
            print(f"{verb}  {move.source} -> {move.target}")
            count += 1
    if not count:
        print("There is no file to move.")
    return 0


def _import(args: argparse.Namespace) -> int:
    """Run `inv import pdfs`, `inv import sheets`, `inv import report` or `inv import move-agency`.

    The exit code is 2 if the command cannot start: the arguments are wrong or
    there is no data root. The exit code is 1 for an error during the work.
    """
    from dullroar_invoicing import settings

    command = f"import {args.kind}"
    if args.kind not in ("pdfs", "sheets", "report", "move-agency"):
        return _not_implemented(command)(args)
    try:
        options = _import_options(args.kind, args.rest)
    except SystemExit as exc:  # argparse printed the help or a usage error.
        return exc.code if isinstance(exc.code, int) else 2
    try:
        data_root = settings.resolve_data_root()
    except settings.SettingsError as exc:
        print(f"inv {command}: {_one_line(exc)}", file=sys.stderr)
        return 2

    from dullroar_invoicing import importer, invoicing, periods, store, timeentries

    try:
        if args.kind == "report":
            print(importer.read_report(data_root), end="")
            return 0
        if args.kind == "move-agency" and not options.dry_run and not options.yes:
            print(
                f"inv {command}: The command moves files. Give --dry-run to list the moves "
                "or --yes to move the files.",
                file=sys.stderr,
            )
            return 1
        if not options.dry_run:
            warning = _lock_warning(timeentries.invoicing_dir(data_root))
            if warning and not options.force:
                print(f"inv {command}: {warning} Use --force to write anyway.", file=sys.stderr)
                return 1
            if warning:
                print(f"Warning: {warning}", file=sys.stderr)
        if args.kind == "move-agency":
            return _move_agency(options, data_root)
        if args.kind == "sheets":
            result = importer.import_sheets(
                data_root,
                options.csvfile,
                client=options.client,
                dry_run=options.dry_run,
                today=_today(args),
            )
        else:
            result = importer.import_pdfs(
                data_root,
                options.paths,
                client=options.client,
                dry_run=options.dry_run,
                accept_warnings=options.accept_warnings,
                seed_rates=options.seed_rates,
                today=_today(args),
            )
    except (
        OSError,
        ValueError,  # Includes ConfigError.
        importer.ImporterError,
        invoicing.InvoiceError,
        periods.PeriodError,
        store.StoreError,
    ) as exc:
        print(f"inv {command}: {_one_line(exc)}", file=sys.stderr)
        return 1
    print(result.report, end="")
    if result.report_path is not None:
        print(f"Saved {result.report_path}")
    return 0


def _gui(args: argparse.Namespace) -> int:
    from dullroar_invoicing import gui  # lazy: Tk is not needed for other commands

    return gui.main()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="inv", description="Local invoicing tool.")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    def add(name: str, help_text: str, handler: Callable | None = None):
        p = sub.add_parser(name, help=help_text, description=help_text)
        p.set_defaults(handler=handler or _not_implemented(name))
        return p

    p = add("init", "Write settings.yaml and create the Invoicing/ skeleton.", _init)
    p.add_argument("--data-root", required=True, metavar="PATH")

    force_help = "write also when the app is open on a different computer"

    p = add("add", "Add a time entry.", _time_command("add", _add))
    p.add_argument("client")
    p.add_argument("hours")
    p.add_argument("text", nargs="?")
    _add_category(p)
    p.add_argument("--date", metavar="D")
    p.add_argument("--force", action="store_true", help=force_help)

    p = add("list", "List time entries (unbilled by default).", _time_command("list", _list))
    p.add_argument("client", nargs="?")
    p.add_argument("--all", action="store_true")
    p.add_argument("--from", dest="from_date", metavar="D")
    p.add_argument("--to", dest="to_date", metavar="D")

    p = add("edit", "Edit a time entry.", _time_command("edit", _edit))
    p.add_argument("id")
    p.add_argument("--date", metavar="D")
    p.add_argument("--hours", metavar="H")
    p.add_argument("--text", help="the new description (it replaces the old one)")
    _add_category(p)
    p.add_argument("--force", action="store_true", help=force_help)

    p = add("rm", "Remove a time entry (refused if billed).", _time_command("rm", _rm))
    p.add_argument("id")
    p.add_argument("--yes", action="store_true")
    p.add_argument("--force", action="store_true", help=force_help)

    p = add(
        "invoice",
        "Build an invoice (draft summary, preview or finalize).",
        _time_command("invoice", _invoice),
    )
    p.add_argument("client")
    p.add_argument("--start", metavar="D")
    p.add_argument("--end", metavar="D")
    p.add_argument("--date", metavar="D")
    p.add_argument("--number", metavar="N")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--preview", action="store_true")
    mode.add_argument("--finalize", action="store_true")
    p.add_argument("--force", action="store_true", help=force_help)

    p = add("invoices", "List invoices.", _time_command("invoices", _invoices))
    p.add_argument("client", nargs="?")
    p.add_argument("--unpaid", action="store_true")

    for name, text in (("sent", "Mark an invoice as sent."), ("paid", "Mark an invoice as paid.")):
        p = add(name, text, _time_command(name, _mark_command(name)))
        p.add_argument("number", metavar="NUMBER|INVOICE_ID")
        p.add_argument("--client", metavar="C")
        p.add_argument("--date", metavar="D")
        p.add_argument("--force", action="store_true", help=force_help)

    p = add("void", "Void an invoice.", _time_command("void", _void))
    p.add_argument("number", metavar="NUMBER|INVOICE_ID")
    p.add_argument("--client", metavar="C")
    p.add_argument("--yes", action="store_true")
    p.add_argument("--force", action="store_true", help=force_help)

    p = add("sql", "Run a saved query.", _sql)
    p.add_argument("name", nargs="?", metavar="NAME")
    p.add_argument("--list", action="store_true", help="list the saved queries")

    add("shell", "Open an interactive SQL shell.", _shell)

    p = add("import", "Import history: pdfs, sheets, report or move-agency.", _import)
    p.add_argument("kind", choices=["pdfs", "sheets", "report", "move-agency"])
    p.add_argument("rest", nargs=argparse.REMAINDER)

    p = add("doctor", "Run health checks.", _doctor)
    p.add_argument("--merge-conflicts", action="store_true")

    add("backup", "Back up the CSV files and config.", _backup)
    add("gui", "Start the GUI.", _gui)
    return parser


def main(argv: Sequence[str] | None = None, today: date | None = None) -> int:
    """Run `inv`. Tests pass `today` so that the date inputs are repeatable."""
    parser = build_parser()
    args = parser.parse_args(argv)
    args.today = today
    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return 0
    return handler(args)


if __name__ == "__main__":
    sys.exit(main())
