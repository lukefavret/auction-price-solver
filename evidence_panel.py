"""Compact keyboard-accessible evidence controls for the live calculator."""
import tkinter as tk
from tkinter import ttk

from auction_evidence import GRADES, clue_text
from english_ui import english
import hud_theme as hud


SOURCE_LABELS = {'公共': 'Public', '竞拍': 'Auction', '个人': 'Personal',
                 '角色': 'Role', '手动': 'Manual', '记录': 'Record'}


def fmt_value(kind, value, upper=None):
    if kind == '最高品质':
        grade = lambda n: GRADES[int(float(n))]
        return grade(value) if upper is None else f'{grade(value)}–{grade(upper)}'
    return str(value) if upper is None else f'{value}–{upper}'


CAUSE_LABELS = {'evidence': 'Evidence', 'inputs': 'Board/settings', 'method': 'Estimator',
                'sampling': 'Sampling'}


def cause_detail(change):
    cause = change.get('cause')
    if cause == 'method':
        return f"{english(change.get('previous_method') or '?')} → {english(change.get('method') or '?')}"
    if cause == 'sampling':
        before, after = change.get('attempts') or (None, None)
        error = (change.get('standard_error') or (None, None))[-1]
        text = 'Same inputs, more sampled batches' if before != after else 'Same inputs and estimator'
        if after:
            text += f' ({before or 0}→{after})'
        if error:
            text += f' · ±{error:,.0f} s.e.'
        return text
    return 'Inputs changed'


def label_fact(fact):
    return english(f"{fact['scope']} · {fact['kind']}")


class EvidencePanel(tk.Frame):
    def __init__(self, parent, reader, catalog):
        super().__init__(parent, bg=hud.PANEL)
        self.reader = reader
        self.catalog = catalog
        self.last = None
        self.rows = {}
        self.details = {}
        tabs = ttk.Notebook(self)
        tabs.pack(fill='both', expand=True)
        clues = ttk.Frame(tabs)
        audit = ttk.Frame(tabs)
        tabs.add(clues, text='Clues')
        tabs.add(audit, text='Forecast changes')
        controls = ttk.Frame(clues)
        controls.pack(fill='x', side='bottom')
        self.add_button = ttk.Button(controls, text='+ Add clue', command=self.add)
        self.add_button.pack(side='left')
        self.edit_button = ttk.Button(controls, text='Edit', command=self.edit)
        self.edit_button.pack(side='left')
        self.lock_button = ttk.Button(controls, text='Lock', command=lambda: self.submit('lock'))
        self.lock_button.pack(side='left')
        self.exclude_button = ttk.Button(controls, text='Exclude', command=lambda: self.submit('exclude'))
        self.exclude_button.pack(side='left')
        self.selection = ttk.Label(clues, anchor='w', width=1)
        self.selection.pack(side='bottom', fill='x', padx=3)
        self.error = ttk.Label(self, anchor='w', width=1, foreground='#b4370d')
        self.error.pack(fill='x', side='bottom', before=tabs)
        self.clues = self.table(clues, (('clue', 'Clue', 210), ('value', 'Value', 70),
                                       ('source', 'Source', 80), ('round', 'Round', 44), ('status', 'Status', 104)))
        self.clues.tag_configure('conflict', foreground='#b4370d')
        self.clues.bind('<<TreeviewSelect>>', self.select)
        self.clues.bind('<Double-Button-1>', lambda _: self.edit())
        self.clues.bind('<Return>', lambda _: self.edit())
        self.change_detail = tk.Text(audit, height=3, wrap='word', state='disabled', font=(hud.UI, 9))
        self.change_detail.pack(side='bottom', fill='x')
        self.changes = self.table(audit, (('input', 'Inference input or EV change', 265),
                                         ('value', 'Value / changed inputs', 230)))
        self.changes.bind('<<TreeviewSelect>>', self.inspect_change)

    @staticmethod
    def table(parent, columns):
        box = ttk.Frame(parent)
        box.pack(fill='both', expand=True)
        names = tuple(key for key, _, _ in columns)
        table = ttk.Treeview(box, columns=names, show='headings', selectmode='browse', height=4)
        bar = ttk.Scrollbar(box, orient='vertical', command=table.yview)
        table.configure(yscrollcommand=bar.set)
        bar.pack(side='right', fill='y')
        table.pack(side='left', fill='both', expand=True)
        for key, label, size in columns:
            table.heading(key, text=label)
            table.column(key, width=size, minwidth=35, stretch=key == names[0])
        return table

    @staticmethod
    def button_text(view):
        count = sum(bool(row.conflicts) for row in view[3])
        return f'Evidence · {count}!' if count else 'Evidence'

    @staticmethod
    def update_table(table, entries):
        ids = tuple(entries)
        for identity in set(table.get_children()) - set(ids):
            table.delete(identity)
        for index, (identity, (values, tags)) in enumerate(entries.items()):
            if table.exists(identity):
                if tuple(map(str, table.item(identity, 'values'))) != tuple(map(str, values)) or table.item(identity, 'tags') != tags:
                    table.item(identity, values=values, tags=tags)
                if table.index(identity) != index:
                    table.move(identity, '', index)
            else:
                table.insert('', index, iid=identity, values=values, tags=tags)

    def refresh(self):
        (auction, version, stage, rows, offers, active, facts, signals, changes) = self.reader.evidence_view
        self.error.configure(text=self.reader.evidence_error or '')
        signature = auction, version, stage
        if signature == self.last:
            return
        if self.last and self.last[0] != auction:
            self.clues.delete(*self.clues.get_children())
            self.changes.delete(*self.changes.get_children())
            self.inspect_change()
        self.last = signature
        self.rows = {str(row.id): row for row in (*rows, *offers)}
        acquired = sorted(rows, key=lambda row: (not bool(row.conflicts), row.excluded, row.id))
        entries = {}
        for row in (*acquired, *offers):
            fact = row.fact
            title = label_fact(fact) if fact else english(row.text)
            value = fmt_value(fact['kind'], fact['value'], fact.get('upper')) if fact else ''
            status = 'Offered' if row.offered else 'Acquired'
            if row.id in active:
                status = 'Offered · Signal' if row.offered else 'In use'
            if row.excluded:
                status = 'Excluded'
            if row.locked:
                status += ' · Locked'
            source = SOURCE_LABELS.get(row.source, row.source)
            if row.manual and row.source != '手动':
                source += ' / manual'
            entries[str(row.id)] = ((title, value, source, row.round or '?', status),
                                    ('conflict',) if row.conflicts else ())
        self.update_table(self.clues, entries)
        self.select()
        entries = {}
        self.details = {}
        for i, change in reversed(list(enumerate(changes))):
            summary = f"EV {change['before']:,.0f} → {change['after']:,.0f}"
            cause = CAUSE_LABELS.get(change.get('cause'), 'Change')
            inputs = [english(value) for value in change['changes']]
            detail = '\n'.join(inputs) if inputs else 'No recorded input changed.'
            detail = f'{cause}. ' + cause_detail(change) + '\n' + detail
            entries[f'ev-{i}'] = ((f'{summary} · {cause}', ', '.join(inputs) if inputs else cause_detail(change)), ())
            self.details[f'ev-{i}'] = summary + '\n' + detail
        for i, (key, low, high) in enumerate(facts):
            scope, kind = key.split('/', 1)
            title, value = english(f'{scope} · {kind}'), fmt_value(kind, f'{low:g}', f'{high:g}' if low != high else None)
            entries[f'fact-{i}'] = ((title, value), ())
            self.details[f'fact-{i}'] = f'{title}  {value}\nDerived from acquired clues, observed board, or the inference settings.'
        for i, signal in enumerate(signals):
            entries[f'signal-{i}'] = ((signal, ''), ())
            self.details[f'signal-{i}'] = signal
        self.update_table(self.changes, entries)
        self.inspect_change()

    def selected(self):
        selected = self.clues.selection()
        return self.rows.get(selected[0]) if selected else None

    def select(self, event=None):
        row = self.selected()
        stage = self.last[2] if self.last else ''
        playing = bool(stage and stage not in ('结算', '选场', '角色选择'))
        self.add_button.configure(state='normal' if playing else 'disabled')
        self.edit_button.configure(state='normal' if row and playing and not row.offered else 'disabled')
        self.lock_button.configure(state='normal' if row and playing and not row.offered else 'disabled',
                                   text='Unlock' if row and row.locked else 'Lock')
        self.exclude_button.configure(state='normal' if row and playing else 'disabled',
                                      text='Restore' if row and row.excluded else 'Exclude')
        detail = ''
        if row:
            origin = 'Manual correction' if row.manual else english(row.acquisition)
            detail = ' · '.join(filter(None, (english(row.text), origin)))
            if row.conflicts:
                value, upper, source, turn, channel = row.conflicts[-1]
                alternative = fmt_value(row.fact['kind'], value, upper) if row.fact and channel != 'Card identity' else english(value)
                detail = f'Conflict ({len(row.conflicts)}) · {alternative} · {SOURCE_LABELS.get(source, source)} · R{turn or "?"}'
        self.selection.configure(text=detail)

    def inspect_change(self, event=None):
        selected = self.changes.selection()
        self.change_detail.configure(state='normal')
        self.change_detail.delete('1.0', 'end')
        if selected:
            self.change_detail.insert('1.0', self.details.get(selected[0], ''))
        self.change_detail.configure(state='disabled')

    def submit(self, action, row=None, *, auction=None, **fields):
        row = row or self.selected()
        self.reader.evidence_requests.put((self.last[0] if auction is None else auction, action,
                                           row.id if row else None, fields))

    def edit(self):
        row = self.selected()
        if row and self.edit_button['state'] != 'disabled':
            self.editor('edit', row)

    def add(self):
        if self.add_button['state'] != 'disabled':
            self.editor('add', self.selected())

    def editor(self, action, row):
        auction = self.last[0]
        initial_cid = cid = row.cid if row else None
        editing = action == 'edit'
        window = tk.Toplevel(self)
        window.title('Edit clue' if editing else 'Add acquired clue')
        window.transient(self.winfo_toplevel())
        window.attributes('-topmost', True)
        window.bind('<Escape>', lambda _: window.destroy())
        body = ttk.Frame(window, padding=8)
        body.pack(fill='both', expand=True)
        query = tk.StringVar()
        search = ttk.Entry(body, textvariable=query, width=52)
        results = tk.Listbox(body, height=7, width=52, exportselection=False)
        ids = []
        options = [(item, english(text.replace('{0}', '…').replace('{1}', '…')))
                   for item, text in self.catalog.texts.items()]
        selected_label = ttk.Label(body, wraplength=400)
        selected_label.pack(fill='x')
        if not editing:
            search.pack(fill='x')
            results.pack(fill='both', expand=True, pady=(2, 6))
        fields = ttk.Frame(body)
        fields.pack(fill='x')
        value = tk.StringVar()
        second = tk.StringVar()
        turn = tk.StringVar(value=str(row.round) if row and row.round else '')
        value_box = ttk.Entry(fields, textvariable=value, width=18)
        second_box = ttk.Entry(fields, textvariable=second, width=18)
        value_label = ttk.Label(fields)
        value_label.grid(row=0, column=0, sticky='w', padx=(0, 4))
        value_box.grid(row=0, column=1, sticky='w')
        second_box.grid(row=0, column=2, sticky='w', padx=3)
        ttk.Label(fields, text='Acquisition round').grid(row=1, column=0, sticky='w', pady=3)
        ttk.Combobox(fields, textvariable=turn, values=('', '1', '2', '3', '4'), width=6,
                     state='readonly').grid(row=1, column=1, sticky='w')
        locations = {label: key for key, label in SOURCE_LABELS.items() if key != '记录'}
        source = tk.StringVar(value=SOURCE_LABELS.get(row.source, 'Manual') if row and row.offered else 'Manual')
        if not editing:
            ttk.Label(fields, text='Source').grid(row=2, column=0, sticky='w')
            ttk.Combobox(fields, textvariable=source, values=tuple(locations), width=14,
                         state='readonly').grid(row=2, column=1, sticky='w')
        error = ttk.Label(body, foreground='#b4370d')
        error.pack(fill='x')
        buttons = ttk.Frame(body)
        buttons.pack(fill='x', pady=(4, 0))
        ttk.Button(buttons, text='Cancel', command=window.destroy).pack(side='right')
        values_needed = 0

        def choose(item):
            nonlocal cid, values_needed
            cid = item
            template = self.catalog.texts.get(cid, row.text if row else '')
            fact = row.fact if editing else None
            values_needed = 2 if '{1}' in template else 1 if '{0}' in template else int(bool(fact and not cid))
            if fact and not cid and 'upper' in fact:
                values_needed = 2
            selected_label.configure(text=label_fact(fact) if fact and not cid else english(
                template.replace('{0}', '…').replace('{1}', '…')))
            label = 'Category' if cid in (5001, 5002, 5004) else 'Grade (C–Z)' if cid == 8001 else 'Value'
            value_label.configure(text=label if values_needed else '')
            for field, needed in ((value_box, values_needed >= 1), (second_box, values_needed == 2)):
                if needed:
                    field.grid()
                else:
                    field.grid_remove()
            value.set('')
            second.set('')
            if fact:
                value.set(fmt_value(fact['kind'], fact['value']))
                if 'upper' in fact:
                    second.set(fmt_value(fact['kind'], fact['upper']))
            elif editing and cid in self.catalog.patterns:
                match = self.catalog.patterns[cid].fullmatch(clue_text(row.text))
                if match:
                    value.set(match[1])
                    if values_needed == 2:
                        second.set(match[2])

        def search_catalog(*_):
            nonlocal ids
            terms = query.get().casefold().split()
            matches = [(item, name) for item, name in options if all(term in
                       f'{item} {name} {self.catalog.texts[item]}'.casefold() for term in terms)]
            ids = [item for item, _ in matches]
            results.delete(0, 'end')
            for item, name in matches:
                results.insert('end', f'{name}  #{item}')
            if ids:
                results.selection_set(0)
                choose(ids[0])
            else:
                choose(None)

        def save(event=None):
            try:
                if cid is None and not editing:
                    raise ValueError('Select a clue from the catalog.')
                raw = (value.get().strip(), second.get().strip())[:values_needed]
                if cid:
                    text, fact = self.catalog.parse_entry(cid, raw)
                elif row.fact:
                    text, fact = row.text, self.catalog.edit_value(row.fact, raw)
                else:
                    raise ValueError('Use the catalog to add the corrected clue.')
                if fact:
                    fact['owner'] = row.fact.get('owner', '1P') if editing and row.fact else (
                        '公共' if locations.get(source.get()) == '公共' else '1P')
                    fact['source'] = '手动'
                self.submit(action, row, auction=auction, cid=cid, text=text, fact=fact,
                            acquisition_round=int(turn.get()) if turn.get() else None,
                            acquisition_source=locations.get(source.get()) if not editing else None)
                window.destroy()
            except (ValueError, IndexError) as exc:
                error.configure(text=str(exc))

        ttk.Button(buttons, text='Save & lock' if editing else 'Add & lock', command=save).pack(side='right')
        window.bind('<Return>', save)
        if editing:
            choose(cid)
            if values_needed:
                value_box.focus_set()
                value_box.select_range(0, 'end')
        else:
            query.trace_add('write', search_catalog)
            search_catalog()
            if initial_cid in ids:
                index = ids.index(initial_cid)
                results.selection_clear(0, 'end')
                results.selection_set(index)
                results.see(index)
                choose(initial_cid)
            results.bind('<<ListboxSelect>>', lambda _: choose(ids[results.curselection()[0]]) if results.curselection() else None)
            search.bind('<Down>', lambda _: results.focus_set())
            search.focus_set()
        window.grab_set()
