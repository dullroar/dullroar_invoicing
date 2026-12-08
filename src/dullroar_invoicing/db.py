"""The query layer (spec 6.2).

One DuckDB connection in memory has views over the CSV files of the data root.
The module never creates a `.duckdb` file. It also finds and runs the saved
queries in `sql/`, and it has the loop of `inv shell`.
"""

from __future__ import annotations

import os
import re
import sys
from datetime import date
from pathlib import Path
from typing import TextIO

import duckdb

from dullroar_invoicing import settings, store

VIEWS_NAME = "views"
TIME_FILES_MARK = "{time_files}"
PROMPT = "duckdb> "
MORE_PROMPT = "   ...> "
QUIT_COMMANDS = (".quit", ".exit")

_YEAR_FILE = re.compile(r"\d{4}\.csv")


class DbError(Exception):
    """A query-layer problem. The message is one line for the user."""


def _one_line(error: Exception) -> str:
    """Return the text of an error as one line."""
    return " ".join(str(error).split())


def _quote(text: str) -> str:
    """Return the text as an SQL string literal."""
    return "'" + text.replace("'", "''") + "'"


def sql_dir() -> Path:
    """Return the folder that has `views.sql` and the saved queries.

    An installed wheel has the folder in the package. A source checkout has it
    at the top of the repository. So the result does not depend on the current
    directory.
    """
    here = Path(__file__).resolve()
    for folder in (here.parent / "sql", here.parents[2] / "sql"):
        if (folder / f"{VIEWS_NAME}.sql").is_file():
            return folder
    raise DbError("Cannot find the sql/ folder of the app. Install the app again.")


def list_queries() -> list[str]:
    """Return the names of the saved queries, in name order."""
    return sorted(path.stem for path in sql_dir().glob("*.sql") if path.stem != VIEWS_NAME)


def read_query(name: str) -> str:
    """Return the SQL text of a saved query."""
    if name not in list_queries():
        raise DbError(f"There is no saved query '{name}'. Run: inv sql --list")
    return (sql_dir() / f"{name}.sql").read_text(encoding="utf-8")


def year_files(invoicing_dir: str | os.PathLike[str]) -> list[str]:
    """Return the real year files as `time/YYYY.csv`, in name order.

    A conflict copy of a sync tool (for example `time/2026-HOST.csv`) does not
    have this name form. So it is not in the result.
    """
    folder = Path(invoicing_dir) / store.TIME_DIR
    if not folder.is_dir():
        return []
    return sorted(
        f"{store.TIME_DIR}/{path.name}"
        for path in folder.iterdir()
        if path.is_file() and _YEAR_FILE.fullmatch(path.name)
    )


def connect(
    data_root: str | os.PathLike[str], today: date | None = None
) -> duckdb.DuckDBPyConnection:
    """Return a connection in memory with the views over the CSV files.

    The function first makes sure that `time/<current year>.csv` exists (header
    only). Then the list of year files is never empty. `today` is for tests.
    """
    invoicing_dir = Path(data_root).expanduser() / settings.INVOICING_DIR
    if not invoicing_dir.is_dir():
        raise DbError(f"Cannot find {invoicing_dir}. Run: inv init --data-root PATH")
    year = (today or date.today()).year
    current = invoicing_dir / store.TIME_DIR / f"{year}.csv"
    if not current.exists():
        store.atomic_write_csv(current, settings.TIME_HEADER, [])

    files = ", ".join(_quote(name) for name in year_files(invoicing_dir))
    views = (sql_dir() / f"{VIEWS_NAME}.sql").read_text(encoding="utf-8")
    con = duckdb.connect()  # In memory. Never give a file name here.
    try:
        con.execute(f"SET file_search_path = {_quote(str(invoicing_dir))}")
        con.execute(views.replace(TIME_FILES_MARK, f"[{files}]"))
    except duckdb.Error as error:
        con.close()
        raise DbError(f"Cannot create the views: {_one_line(error)}") from None
    return con


def run_query(con: duckdb.DuckDBPyConnection, name: str) -> None:
    """Run a saved query and print the result as a table."""
    text = read_query(name)
    try:
        result = con.sql(text)
        if result is not None:
            result.show()
    except duckdb.Error as error:
        raise DbError(f"The saved query '{name}' failed: {_one_line(error)}") from None


def _read_line(stream: TextIO | None, prompt: str) -> str | None:
    """Return the next input line. Return None at the end of the input."""
    if stream is None:
        try:
            return input(prompt)
        except EOFError:
            return None
    line = stream.readline()
    return line if line else None


def run_shell(
    con: duckdb.DuckDBPyConnection,
    stream: TextIO | None = None,
    out: TextIO | None = None,
) -> int:
    """Run the loop of `inv shell`. Return the number of statements that ran.

    A statement can have many lines. It ends with `;`. The line `.quit` stops
    the loop. So does the end of the input. An SQL error prints one line and the
    loop continues. With no `stream`, the function reads from the keyboard with
    `input`. A test passes a string stream.
    """
    target = sys.stdout if out is None else out
    count = 0
    pending: list[str] = []
    while True:
        line = _read_line(stream, MORE_PROMPT if pending else PROMPT)
        if line is None:
            break
        text = line.strip()
        if not pending and text.lower() in QUIT_COMMANDS:
            break
        if not text:
            continue
        pending.append(text)
        if not text.endswith(";"):
            continue
        statement = "\n".join(pending)
        pending = []
        try:
            result = con.sql(statement)
            if result is not None:
                result.show()
            count += 1
        except duckdb.Error as error:
            print(f"Error: {_one_line(error)}", file=target)
    return count
