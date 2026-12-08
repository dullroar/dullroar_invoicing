"""The Tkinter GUI (spec 11.2): the start-up, the main window and its dialogs.

The start-up has the first-run folder picker, the lock warning dialog and the
yellow banner for warnings.

This module has no business logic. It shows widgets and calls `guilogic.py`.
It makes widgets only inside functions, so the import works without a display.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path

from dullroar_invoicing import guilogic, openfile, settings

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
except ImportError:  # This Python has no Tk. `main` reports it.
    tk = None

TITLE = "Invoicing"
SIZE = "1000x650"
BANNER_BACKGROUND = "#fff3b0"
BANNER_FOREGROUND = "#3d3200"
COLUMN_WIDTHS = {"date": 100, "hours": 70, "amount": 100, "description": 640}
INVOICE_COLUMN_WIDTHS = {
    "client": 70,
    "number": 70,
    "date": 100,
    "period": 200,
    "hours": 70,
    "amount": 100,
    "sent": 100,
    "paid": 100,
    "status": 70,
}
NUMERIC_COLUMNS = ("hours", "amount", "number")
SUMMARY_DELAY_MS = 300
PAD = 6


def _set_theme(root: tk.Tk) -> None:
    try:
        import sv_ttk

        sv_ttk.set_theme("light")
    except ImportError:
        ttk.Style(root).theme_use("clam")


def _show_error(parent: tk.Misc, error: BaseException) -> None:
    messagebox.showerror(TITLE, guilogic.message(error), parent=parent)


class _EntryFields:
    """The widgets for one entry: client, date, category boxes and hours.

    The main window and the edit dialog use the same fields.
    """

    def __init__(
        self,
        parent: tk.Misc,
        clients: list[str],
        categories: list[str],
        on_enter: Callable[[], None],
    ) -> None:
        self.client = tk.StringVar(parent)
        self.date = tk.StringVar(parent)
        self.hours = tk.StringVar(parent)
        self.boxes = {name: tk.StringVar(parent) for name in categories}

        bar = ttk.Frame(parent)
        bar.pack(fill="x", padx=PAD, pady=PAD)
        ttk.Label(bar, text="Client").pack(side="left")
        self.client_box = ttk.Combobox(
            bar, textvariable=self.client, values=clients, state="readonly", width=12
        )
        self.client_box.pack(side="left", padx=(PAD, 2 * PAD))
        ttk.Label(bar, text="Date").pack(side="left")
        self.date_entry = ttk.Entry(bar, textvariable=self.date, width=12)
        self.date_entry.pack(side="left", padx=(PAD, 2 * PAD))
        grid = ttk.Frame(parent)
        grid.pack(fill="x", padx=PAD)
        grid.columnconfigure(1, weight=1)
        self.first_entry = self.date_entry
        for row, name in enumerate(categories):
            ttk.Label(grid, text=name).grid(row=row, column=0, sticky="w", pady=2)
            box = ttk.Entry(grid, textvariable=self.boxes[name])
            box.grid(row=row, column=1, sticky="ew", padx=(PAD, 0), pady=2)
            box.bind("<Return>", lambda _event: on_enter())
            if row == 0:
                self.first_entry = box

        self.bar = ttk.Frame(parent)
        self.bar.pack(fill="x", padx=PAD, pady=PAD)
        ttk.Label(self.bar, text="Hours").pack(side="left")
        self.hours_entry = ttk.Entry(self.bar, textvariable=self.hours, width=8)
        self.hours_entry.pack(side="left", padx=(PAD, 2 * PAD))
        self.hours_entry.bind("<Return>", lambda _event: on_enter())

        for key in ("<plus>", "<KP_Add>"):
            self.date_entry.bind(key, lambda _event: self._step(1))
        for key in ("<minus>", "<KP_Subtract>"):
            self.date_entry.bind(key, lambda _event: self._step(-1))

    def _step(self, days: int) -> str | None:
        stepped = guilogic.step_date(self.date.get(), days, date.today())
        if stepped is None:
            return None  # The box has no full date. The key is a normal character.
        self.date.set(stepped)
        self.date_entry.icursor("end")
        return "break"  # The key does not go into the box.

    def box_texts(self) -> dict[str, str]:
        return {name: var.get() for name, var in self.boxes.items()}

    def set_boxes(self, texts: dict[str, str]) -> None:
        for name, var in self.boxes.items():
            var.set(texts.get(name, ""))


class MainWindow:
    """The main window: top bar, category boxes, list, footer and buttons."""

    def __init__(self, root: tk.Tk, data_root: Path, banner: str = "") -> None:
        self.root = root
        self.data_root = data_root
        self.config = guilogic.load(data_root)
        self.rows: dict[str, guilogic.EntryRow] = {}
        first = guilogic.start_client(self.config, settings.get_last_client())

        root.title(TITLE)
        root.geometry(SIZE)
        if banner:
            self._build_banner(banner)
        categories = [category.name for category in self.config.categories]
        self.fields = _EntryFields(
            root, guilogic.active_clients(self.config), categories, self.add_entry
        )
        self.fields.client.set(first)
        self.fields.date.set(date.today().isoformat())
        self.fields.client_box.bind("<<ComboboxSelected>>", lambda _event: self.client_changed())
        add_button = ttk.Button(self.fields.bar, text="Add", command=self.add_entry)
        add_button.pack(side="left")

        def add_on_enter(_event: tk.Event) -> str:
            add_button.invoke()
            return "break"

        add_button.bind("<Return>", add_on_enter)

        self._build_buttons()
        self.footer = ttk.Label(root, anchor="w")
        self.footer.pack(side="bottom", fill="x", padx=PAD)
        self._build_list()

        self.refresh()
        self.fields.first_entry.focus_set()

    def _build_banner(self, text: str) -> None:
        """Show the warnings of the start-up in a yellow banner. It does not block the window."""
        frame = tk.Frame(self.root, background=BANNER_BACKGROUND)
        frame.pack(side="top", fill="x")
        close = tk.Button(frame, text="Dismiss", command=frame.destroy, relief="flat")
        close.configure(background=BANNER_BACKGROUND, foreground=BANNER_FOREGROUND)
        close.pack(side="right", anchor="n", padx=PAD, pady=PAD)
        label = tk.Label(frame, text=text, anchor="w", justify="left")
        label.configure(background=BANNER_BACKGROUND, foreground=BANNER_FOREGROUND)
        label.pack(side="left", fill="x", expand=True, padx=PAD, pady=PAD)
        label.bind("<Configure>", lambda event: label.configure(wraplength=event.width))

    def _build_list(self) -> None:
        frame = ttk.Frame(self.root)
        frame.pack(fill="both", expand=True, padx=PAD, pady=PAD)
        self.tree = ttk.Treeview(
            frame, columns=guilogic.COLUMNS, show="headings", selectmode="browse"
        )
        for column in guilogic.COLUMNS:
            numeric = column in ("hours", "amount")
            self.tree.heading(column, text=guilogic.HEADINGS[column])
            self.tree.column(
                column,
                width=COLUMN_WIDTHS[column],
                anchor="e" if numeric else "w",
                stretch=column == "description",
            )
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda _event: self.edit_selected())
        self.tree.bind("<Return>", lambda _event: self.edit_selected())
        self.tree.bind("<Delete>", lambda _event: self.delete_selected())

    def _build_buttons(self) -> None:
        bar = ttk.Frame(self.root)
        bar.pack(side="bottom", fill="x", padx=PAD, pady=PAD)
        buttons = (
            ("Invoice…", self.open_invoice_dialog),
            ("Invoices", self.open_invoices_window),
            ("Open folder", self.open_folder),
            ("Refresh", self.refresh),
        )
        for text, command in buttons:
            ttk.Button(bar, text=text, command=command).pack(side="left", padx=(0, PAD))

    def client(self) -> str:
        return self.fields.client.get()

    def client_changed(self) -> None:
        try:
            settings.set_last_client(self.client())
        except guilogic.ERRORS as error:
            _show_error(self.root, error)
        self.refresh()

    def refresh(self) -> None:
        """Read the data again and show the unbilled entries of the client."""
        try:
            self.config = guilogic.load(self.data_root)
            rows = guilogic.entry_rows(self.data_root, self.client(), date.today())
        except guilogic.ERRORS as error:
            _show_error(self.root, error)
            return
        self.rows = {row.id: row for row in rows}
        self.tree.delete(*self.tree.get_children())
        for row in rows:
            self.tree.insert("", "end", iid=row.id, values=row.values())
        if rows:
            self.tree.see(rows[-1].id)
        self.footer.configure(text=guilogic.footer_text(rows))

    def add_entry(self) -> None:
        fields = self.fields
        try:
            guilogic.add_entry(
                self.data_root,
                self.config,
                self.client(),
                fields.date.get(),
                fields.hours.get(),
                fields.box_texts(),
                date.today(),
            )
        except guilogic.ERRORS as error:
            _show_error(self.root, error)
            return
        fields.hours.set("")
        fields.set_boxes({})
        self.refresh()
        fields.first_entry.focus_set()

    def _selected(self) -> guilogic.EntryRow | None:
        selection = self.tree.selection()
        return self.rows.get(selection[0]) if selection else None

    def edit_selected(self) -> None:
        row = self._selected()
        if row is None:
            return
        try:
            form = guilogic.edit_form(self.data_root, row.id, self.config)
        except guilogic.ERRORS as error:
            _show_error(self.root, error)
            self.refresh()
            return
        EditDialog(self, form)

    def delete_selected(self) -> None:
        row = self._selected()
        if row is None:
            return
        if not messagebox.askyesno(TITLE, guilogic.delete_question(row), parent=self.root):
            return
        try:
            guilogic.delete_entry(self.data_root, row.id)
        except guilogic.ERRORS as error:
            _show_error(self.root, error)
        self.refresh()

    def open_folder(self) -> None:
        try:
            openfile.open_path(guilogic.pdf_folder(self.data_root, self.config, self.client()))
        except guilogic.ERRORS as error:
            _show_error(self.root, error)

    def open_invoice_dialog(self) -> None:
        try:
            self.config = guilogic.load(self.data_root)
            form = guilogic.invoice_defaults(
                self.data_root, self.config, self.client(), date.today()
            )
        except guilogic.ERRORS as error:
            _show_error(self.root, error)
            return
        InvoiceDialog(self, form)

    def open_invoices_window(self) -> None:
        try:
            self.config = guilogic.load(self.data_root)
        except guilogic.ERRORS as error:
            _show_error(self.root, error)
            return
        InvoicesWindow(self)


class EditDialog:
    """The edit dialog of one entry. It has the same fields as the main window."""

    def __init__(self, window: MainWindow, form: guilogic.EditForm) -> None:
        self.window = window
        self.form = form
        self.top = tk.Toplevel(window.root)
        self.top.title("Edit entry")
        self.top.transient(window.root)
        self.fields = _EntryFields(
            self.top,
            guilogic.edit_clients(window.config, form),
            list(form.boxes),
            self.save,
        )
        self.fields.client.set(form.client)
        self.fields.date.set(form.date)
        self.fields.hours.set(form.hours)
        self.fields.set_boxes(form.boxes)

        bar = ttk.Frame(self.top)
        bar.pack(fill="x", padx=PAD, pady=PAD)
        ttk.Button(bar, text="Cancel", command=self.top.destroy).pack(side="right")
        ttk.Button(bar, text="Save", command=self.save).pack(side="right", padx=PAD)
        self.top.bind("<Escape>", lambda _event: self.top.destroy())
        self.top.minsize(600, 0)
        self.top.grab_set()
        self.fields.hours_entry.focus_set()

    def save(self) -> None:
        fields = self.fields
        try:
            guilogic.save_entry(
                self.window.data_root,
                self.window.config,
                self.form,
                fields.client.get(),
                fields.date.get(),
                fields.hours.get(),
                fields.box_texts(),
                date.today(),
            )
        except guilogic.ERRORS as error:
            _show_error(self.top, error)
            return
        self.top.destroy()
        self.window.refresh()


def _build_tree(
    parent: tk.Misc,
    columns: tuple[str, ...],
    headings: dict[str, str],
    widths: dict[str, int],
    height: int,
) -> ttk.Treeview:
    """Make a list with a scroll bar in its own frame. Return the list."""
    frame = ttk.Frame(parent)
    frame.pack(fill="both", expand=True, padx=PAD, pady=PAD)
    tree = ttk.Treeview(frame, columns=columns, show="headings", selectmode="browse")
    tree.configure(height=height)
    for column in columns:
        tree.heading(column, text=headings[column])
        tree.column(
            column,
            width=widths[column],
            anchor="e" if column in NUMERIC_COLUMNS else "w",
            stretch=column in ("description", "period"),
        )
    scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    tree.pack(side="left", fill="both", expand=True)
    return tree


class InvoiceDialog:
    """The invoice dialog: period, number, date, a live summary and the buttons."""

    def __init__(self, window: MainWindow, form: guilogic.InvoiceForm) -> None:
        self.window = window
        self.form = form
        self.pending: str | None = None
        self.top = tk.Toplevel(window.root)
        self.top.title(f"Invoice for {form.client}")
        self.top.transient(window.root)

        self.start = tk.StringVar(self.top, form.start)
        self.end = tk.StringVar(self.top, form.end)
        self.number = tk.StringVar(self.top, form.number)
        self.date = tk.StringVar(self.top, form.date)

        grid = ttk.Frame(self.top)
        grid.pack(fill="x", padx=PAD, pady=PAD)
        fields = (
            ("Period start", self.start),
            ("Period end", self.end),
            ("Invoice number", self.number),
            ("Invoice date", self.date),
        )
        for row, (text, var) in enumerate(fields):
            ttk.Label(grid, text=text).grid(row=row, column=0, sticky="w", pady=2)
            entry = ttk.Entry(grid, textvariable=var, width=14)
            entry.grid(row=row, column=1, sticky="w", padx=(PAD, 0), pady=2)
            var.trace_add("write", lambda *_args: self._schedule())
            if row == 0:
                first = entry
        if form.expected_pay_date:
            text = f"Expected pay date: {form.expected_pay_date}"
            ttk.Label(grid, text=text).grid(row=1, column=2, sticky="w", padx=(2 * PAD, 0))

        self.tree = _build_tree(
            self.top, guilogic.COLUMNS, guilogic.HEADINGS, COLUMN_WIDTHS, height=8
        )
        self.summary = ttk.Label(self.top, anchor="w")
        self.summary.pack(fill="x", padx=PAD)

        bar = ttk.Frame(self.top)
        bar.pack(fill="x", padx=PAD, pady=PAD)
        ttk.Button(bar, text="Cancel", command=self.close).pack(side="right")
        ttk.Button(bar, text="Finalize", command=self.finalize).pack(side="right", padx=PAD)
        ttk.Button(bar, text="Preview", command=self.preview).pack(side="right")
        self.top.bind("<Escape>", lambda _event: self.close())
        self.top.protocol("WM_DELETE_WINDOW", self.close)
        self.top.grab_set()
        self.update_summary()
        first.focus_set()

    def close(self) -> None:
        if self.pending is not None:
            self.top.after_cancel(self.pending)
            self.pending = None
        self.top.destroy()

    def _schedule(self) -> None:
        """Update the summary a short time after the last key."""
        if self.pending is not None:
            self.top.after_cancel(self.pending)
        self.pending = self.top.after(SUMMARY_DELAY_MS, self.update_summary)

    def _draft(self) -> guilogic.Draft:
        return guilogic.build_invoice(
            self.window.data_root,
            self.window.config,
            self.form.client,
            self.start.get(),
            self.end.get(),
            self.number.get(),
            self.date.get(),
            date.today(),
        )

    def update_summary(self) -> None:
        """Build the draft again and show its lines and totals, or the error."""
        self.pending = None
        self.tree.delete(*self.tree.get_children())
        try:
            draft = self._draft()
        except guilogic.ERRORS as error:
            self.summary.configure(text=guilogic.message(error))
            return
        for values in guilogic.line_rows(draft):
            self.tree.insert("", "end", values=values)
        self.summary.configure(text=guilogic.summary_text(draft))

    def preview(self) -> None:
        try:
            guilogic.preview_invoice(self.window.config, self._draft())
        except guilogic.ERRORS as error:
            _show_error(self.top, error)

    def finalize(self) -> None:
        try:
            final = guilogic.finalize_invoice(
                self.window.data_root, self.window.config, self._draft()
            )
        except guilogic.ERRORS as error:
            _show_error(self.top, error)
            return
        self.close()
        self.window.refresh()
        SavedDialog(self.window, final)


class SavedDialog:
    """The message after Finalize, with the buttons "Open PDF" and "Open folder"."""

    def __init__(self, window: MainWindow, invoice: guilogic.Invoice) -> None:
        self.window = window
        self.invoice = invoice
        self.top = tk.Toplevel(window.root)
        self.top.title(TITLE)
        self.top.transient(window.root)
        text = guilogic.saved_text(invoice)
        ttk.Label(self.top, text=text).pack(padx=4 * PAD, pady=2 * PAD)
        bar = ttk.Frame(self.top)
        bar.pack(fill="x", padx=PAD, pady=PAD)
        ttk.Button(bar, text="Close", command=self.top.destroy).pack(side="right")
        folder = ttk.Button(bar, text="Open folder", command=self.open_folder)
        folder.pack(side="right", padx=PAD)
        ttk.Button(bar, text="Open PDF", command=self.open_pdf).pack(side="right")
        self.top.bind("<Escape>", lambda _event: self.top.destroy())
        self.top.grab_set()

    def _open(self, folder: bool) -> None:
        try:
            path = guilogic.invoice_pdf(self.window.data_root, self.invoice)
            openfile.open_path(path.parent if folder else path)
        except guilogic.ERRORS as error:
            _show_error(self.top, error)

    def open_pdf(self) -> None:
        self._open(folder=False)

    def open_folder(self) -> None:
        self._open(folder=True)


class InvoicesWindow:
    """The invoices window: the list, the filters and the buttons."""

    def __init__(self, window: MainWindow) -> None:
        self.window = window
        self.rows: dict[str, guilogic.InvoiceRow] = {}
        self.top = tk.Toplevel(window.root)
        self.top.title("Invoices")
        self.top.transient(window.root)

        self.client = tk.StringVar(self.top, guilogic.ALL_CLIENTS)
        self.unpaid = tk.BooleanVar(self.top, False)
        bar = ttk.Frame(self.top)
        bar.pack(fill="x", padx=PAD, pady=PAD)
        ttk.Label(bar, text="Client").pack(side="left")
        box = ttk.Combobox(
            bar,
            textvariable=self.client,
            values=guilogic.filter_clients(window.config),
            state="readonly",
            width=12,
        )
        box.pack(side="left", padx=(PAD, 2 * PAD))
        box.bind("<<ComboboxSelected>>", lambda _event: self.refresh())
        tick = ttk.Checkbutton(bar, text="Unpaid only", variable=self.unpaid)
        tick.configure(command=self.refresh)
        tick.pack(side="left")

        buttons = ttk.Frame(self.top)
        buttons.pack(side="bottom", fill="x", padx=PAD, pady=PAD)
        commands = (
            ("Open PDF", self.open_pdf),
            ("Mark sent", self.mark_sent),
            ("Mark paid", self.mark_paid),
            ("Void", self.void),
        )
        for text, command in commands:
            ttk.Button(buttons, text=text, command=command).pack(side="left", padx=(0, PAD))
        ttk.Button(buttons, text="Close", command=self.top.destroy).pack(side="right")

        self.tree = _build_tree(
            self.top,
            guilogic.INVOICE_COLUMNS,
            guilogic.INVOICE_HEADINGS,
            INVOICE_COLUMN_WIDTHS,
            height=14,
        )
        self.tree.bind("<Double-1>", lambda _event: self.open_pdf())
        self.top.bind("<Escape>", lambda _event: self.top.destroy())
        self.refresh()

    def refresh(self) -> None:
        """Read the invoices again and show the ones that the filters keep."""
        selected = self._selected()
        try:
            rows = guilogic.invoice_rows(
                self.window.data_root, self.client.get(), unpaid_only=self.unpaid.get()
            )
        except guilogic.ERRORS as error:
            _show_error(self.top, error)
            return
        self.rows = {row.id: row for row in rows}
        self.tree.delete(*self.tree.get_children())
        for row in rows:
            self.tree.insert("", "end", iid=row.id, values=row.values())
        if selected is not None and selected.id in self.rows:
            self.tree.selection_set(selected.id)
            self.tree.see(selected.id)
        elif rows:
            self.tree.see(rows[-1].id)

    def _selected(self) -> guilogic.InvoiceRow | None:
        selection = self.tree.selection()
        return self.rows.get(selection[0]) if selection else None

    def _act(self, action: Callable[[guilogic.InvoiceRow], object]) -> None:
        """Do `action` on the selected invoice. Then show the data again."""
        row = self._selected()
        if row is None:
            messagebox.showinfo(TITLE, "Select an invoice first.", parent=self.top)
            return
        try:
            done = action(row)
        except guilogic.ERRORS as error:
            _show_error(self.top, error)
            done = True
        if done is not False:
            self.refresh()

    def open_pdf(self) -> None:
        root = self.window.data_root
        self._act(lambda row: openfile.open_path(guilogic.invoice_pdf(root, row)) or False)

    def mark_sent(self) -> None:
        root = self.window.data_root
        self._act(lambda row: guilogic.mark_invoice_sent(root, row.id, date.today()))

    def mark_paid(self) -> None:
        root = self.window.data_root
        self._act(lambda row: guilogic.mark_invoice_paid(root, row.id, date.today()))

    def void(self) -> None:
        def action(row: guilogic.InvoiceRow) -> object:
            if not messagebox.askyesno(TITLE, guilogic.void_question(row), parent=self.top):
                return False
            guilogic.void_invoice(self.window.data_root, row.id)
            self.window.refresh()  # The entries of the invoice are unbilled again.
            return True

        self._act(action)


def main() -> int:
    """Start the GUI. Return the exit code."""
    if tk is None:
        print("inv gui: this Python has no Tk. Install Tk (tkinter).", file=sys.stderr)
        return 1
    try:
        root = tk.Tk()
    except tk.TclError as error:
        print(f"inv gui: cannot open a window: {guilogic.message(error)}", file=sys.stderr)
        return 1
    _set_theme(root)
    root.withdraw()
    try:
        plan = _startup(root)
        if plan is None:  # The user stopped the start-up.
            root.destroy()
            return 0
        MainWindow(root, plan.data_root, plan.banner)
    except guilogic.ERRORS as error:
        _show_error(root, error)
        root.destroy()
        return 1
    root.deiconify()
    root.mainloop()
    return 0


def _pick_data_root(root: tk.Tk) -> Path | None:
    """Show the first-run folder picker and write `settings.yaml`. Return the data root."""
    messagebox.showinfo(TITLE, guilogic.FIRST_RUN_TEXT, parent=root)
    folder = filedialog.askdirectory(title="Select the data folder", mustexist=True, parent=root)
    if not folder:
        return None
    return guilogic.choose_data_root(folder, date.today())


def _startup(root: tk.Tk) -> guilogic.StartupPlan | None:
    """Do the start-up sequence (spec 11.2). Return None if the user stops it."""
    now = datetime.now().astimezone()
    plan = guilogic.startup(settings.read_settings(), now, release_at_exit=True)
    if plan.needs_data_root:
        chosen = _pick_data_root(root)
        if chosen is None:
            return None
        plan = guilogic.startup(
            settings.read_settings(), now, data_root=chosen, release_at_exit=True
        )
        if plan.needs_data_root:
            raise guilogic.GuiError(plan.findings[0].text)
    if plan.lock_question:
        answer = messagebox.askyesno(
            TITLE, plan.lock_question, icon="warning", default="no", parent=root
        )
        if not answer:
            return None
        guilogic.force_lock(plan.data_root, now, release_at_exit=True)
    if plan.backup_due:
        try:
            guilogic.run_backup(plan.data_root, now)
        except guilogic.ERRORS as error:
            _show_error(root, error)  # The app can start without the backup.
    return plan
