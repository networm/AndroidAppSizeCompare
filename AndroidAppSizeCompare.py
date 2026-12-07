#!/usr/bin/env python
# -*- coding: UTF-8 -*-
"""Compare two APK/AAB zip sizes in a Treeview, using only the Python standard library."""

from __future__ import print_function

import csv
import os
import sys
import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox, ttk

_ROOT = os.path.dirname(os.path.abspath(__file__))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from libs import aab_size_diff as diff  # noqa: E402
from libs.yooasset_manifest import ManifestError  # noqa: E402
import yooasset_unpack  # noqa: E402

APP_TITLE = 'AndroidAppSizeCompare'
SIZE_COLUMN_CHARS = 16
SORT_ASC = '\u25b2'
SORT_DESC = '\u25bc'
HEADINGS = (
    ('name', '#0', '名称'),
    ('old', 'old', '旧大小'),
    ('new', 'new', '新大小'),
    ('diff', 'diff', '差值'),
)

STATUS_LABELS = (
    ('all', '全部'),
    (diff.STATUS_ADDED, '新增'),
    (diff.STATUS_REMOVED, '删除'),
    (diff.STATUS_INCREASED, '变大'),
    (diff.STATUS_DECREASED, '变小'),
    (diff.STATUS_UNCHANGED, '未变'),
)

STATUS_COLORS = {
    diff.STATUS_ADDED: '#0a7a28',
    diff.STATUS_REMOVED: '#c62828',
    diff.STATUS_INCREASED: '#c05600',
    diff.STATUS_DECREASED: '#1565c0',
}


class AndroidAppSizeCompare(object):
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry('1100x720')
        self.root.minsize(860, 520)

        self.old_path = tk.StringVar()
        self.new_path = tk.StringVar()
        self.remap_yoo = tk.BooleanVar(value=True)
        self.size_mode = tk.StringVar(value=diff.SIZE_RAW)
        self.diff_only = tk.BooleanVar(value=True)
        self.query = tk.StringVar()
        self.summary_text = tk.StringVar(value='选择两个 APK/AAB 后点击「比较」。')
        self.status_text = tk.StringVar(value='')

        self.tree_root = None
        self.summary = None
        self._yoo_meta = (False, '')
        self.sort_column = 'name'
        self.sort_reverse = False
        self._open_ids = set()

        self._build()
        self._bind()

    def _build(self):
        pad = {'padx': 8, 'pady': 4}
        top = ttk.Frame(self.root)
        top.pack(fill='x', **pad)

        self._path_row(top, '旧包', self.old_path, 0)
        self._path_row(top, '新包', self.new_path, 1)
        ttk.Button(top, text='交换', command=self._swap_paths).grid(
            row=0, column=4, rowspan=2, padx=(8, 0), sticky='ns')
        top.columnconfigure(1, weight=1)

        opts = ttk.Frame(self.root)
        opts.pack(fill='x', **pad)
        ttk.Checkbutton(opts, text='还原 YooAsset BundleName', variable=self.remap_yoo).pack(side='left')
        ttk.Radiobutton(opts, text='原始大小', value=diff.SIZE_RAW, variable=self.size_mode,
                        command=self._refresh_tree).pack(side='left', padx=(16, 0))
        ttk.Radiobutton(opts, text='压缩大小', value=diff.SIZE_COMPRESSED, variable=self.size_mode,
                        command=self._refresh_tree).pack(side='left', padx=(8, 0))

        filters = ttk.Frame(self.root)
        filters.pack(fill='x', **pad)
        ttk.Checkbutton(filters, text='只看差异', variable=self.diff_only,
                        command=self._refresh_tree).pack(side='left')
        ttk.Label(filters, text='筛选').pack(side='left', padx=(12, 4))
        combo = ttk.Combobox(
            filters, width=8, state='readonly',
            values=[label for _key, label in STATUS_LABELS])
        combo.current(0)
        combo.pack(side='left')
        combo.bind('<<ComboboxSelected>>', lambda _event: self._refresh_tree())
        self._status_combo = combo
        ttk.Label(filters, text='搜索').pack(side='left', padx=(12, 4))
        search = ttk.Entry(filters, textvariable=self.query, width=24)
        search.pack(side='left')
        search.bind('<KeyRelease>', lambda _event: self._refresh_tree())
        ttk.Button(filters, text='比较', command=self.compare).pack(side='right')
        ttk.Button(filters, text='导出 CSV', command=self.export_csv).pack(side='right', padx=(0, 8))

        summary = ttk.Frame(self.root)
        summary.pack(fill='x', **pad)
        ttk.Label(summary, textvariable=self.summary_text, font=('Segoe UI', 11, 'bold')).pack(anchor='w')
        counts = ttk.Frame(summary)
        counts.pack(anchor='w')
        self._count_labels = self._build_count_labels(counts)

        table = ttk.Frame(self.root)
        table.pack(fill='both', expand=True, padx=8, pady=(0, 4))
        columns = ('old', 'new', 'diff')
        self.tree = ttk.Treeview(table, columns=columns, show='tree headings', selectmode='browse')
        size_width = self._size_column_width()
        self.tree.column('#0', width=420, anchor='w', stretch=True)
        for column in ('old', 'new', 'diff'):
            self.tree.column(column, width=size_width, minwidth=size_width, anchor='e', stretch=False)
        for column, tree_id, _title in HEADINGS:
            self.tree.heading(
                tree_id,
                anchor='w' if column == 'name' else 'e',
                command=lambda col=column: self._sort_by(col))
        self._update_headings()
        yscroll = ttk.Scrollbar(table, orient='vertical', command=self.tree.yview)
        xscroll = ttk.Scrollbar(table, orient='horizontal', command=self.tree.xview)
        self.tree.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        self.tree.grid(row=0, column=0, sticky='nsew')
        yscroll.grid(row=0, column=1, sticky='ns')
        xscroll.grid(row=1, column=0, sticky='ew')
        table.rowconfigure(0, weight=1)
        table.columnconfigure(0, weight=1)

        for status, color in STATUS_COLORS.items():
            self.tree.tag_configure(status, foreground=color)

        ttk.Label(self.root, textvariable=self.status_text, anchor='w').pack(fill='x', padx=8, pady=(0, 6))

    def _size_column_width(self):
        heading_font = tkfont.nametofont('TkHeadingFont')
        return heading_font.measure('0' * SIZE_COLUMN_CHARS)

    def _update_headings(self):
        for column, tree_id, title in HEADINGS:
            marker = ''
            if self.sort_column == column:
                marker = ' ' + (SORT_DESC if self.sort_reverse else SORT_ASC)
            self.tree.heading(
                tree_id,
                text=title + marker,
                anchor='w' if column == 'name' else 'e')

    def _theme_bg(self):
        color = ttk.Style().lookup('TFrame', 'background')
        return color or self.root.cget('background')

    def _build_count_labels(self, parent):
        bg = self._theme_bg()
        specs = (
            ('added', diff.STATUS_ADDED, '新增 0'),
            ('removed', diff.STATUS_REMOVED, '删除 0'),
            ('increased', diff.STATUS_INCREASED, '变大 0'),
            ('decreased', diff.STATUS_DECREASED, '变小 0'),
            ('unchanged', None, '未变 0'),
            ('files', None, ''),
        )
        labels = {}
        for index, (key, status, text) in enumerate(specs):
            if index:
                ttk.Label(parent, text='    ').pack(side='left')
            color = STATUS_COLORS.get(status) if status else None
            label = tk.Label(parent, text=text, fg=color or 'SystemWindowText', bg=bg, anchor='w')
            label.pack(side='left')
            labels[key] = label
        return labels

    def _path_row(self, parent, label, variable, row):
        ttk.Label(parent, text=label, width=6).grid(row=row, column=0, sticky='w')
        entry = ttk.Entry(parent, textvariable=variable)
        entry.grid(row=row, column=1, sticky='ew', padx=4)
        ttk.Button(parent, text='浏览', command=lambda: self._browse(variable)).grid(row=row, column=2, padx=(0, 4))
        ttk.Button(parent, text='提取', command=lambda: self._extract(variable)).grid(row=row, column=3)

    def _bind(self):
        self.root.bind('<Return>', lambda _event: self.compare())
        self.tree.bind('<<TreeviewOpen>>', self._on_open)
        self.tree.bind('<<TreeviewClose>>', self._on_close)

    def _read_path(self, variable, write_back=True):
        raw = variable.get() if variable is not None else ''
        cleaned = diff.normalize_user_path(raw)
        if cleaned:
            cleaned = os.path.normpath(cleaned)
        if write_back and cleaned != (raw or ''):
            variable.set(cleaned)
        return cleaned

    def _browse(self, variable):
        current = self._read_path(variable)
        initial = os.path.dirname(current) if current else ''
        path = filedialog.askopenfilename(
            title='选择 APK / AAB / zip',
            initialdir=initial or os.getcwd(),
            filetypes=(
                ('APK / AAB', '*.apk;*.aab'),
                ('Android Package', '*.apk'),
                ('Android App Bundle', '*.aab'),
                ('Zip', '*.zip'),
                ('All files', '*.*'),
            ))
        if path:
            variable.set(os.path.normpath(path))

    def _extract_out_dir(self, path):
        path = os.path.abspath(path)
        if os.path.isdir(path):
            return path
        return os.path.splitext(path)[0]

    def _open_in_explorer(self, directory):
        os.startfile(directory)

    def _extract(self, variable):
        path = self._read_path(variable)
        if not path:
            messagebox.showwarning(APP_TITLE, '请先选择或输入 APK / AAB 路径。')
            return
        if not os.path.exists(path):
            messagebox.showerror(APP_TITLE, '路径不存在：{0}'.format(path))
            return
        out_dir = self._extract_out_dir(path)
        self.status_text.set('正在提取...')
        self.root.update_idletasks()
        try:
            yooasset_unpack.unpack_package(path, out_dir)
        except ManifestError as exc:
            self.status_text.set('')
            messagebox.showerror(APP_TITLE, str(exc))
            return
        except OSError as exc:
            self.status_text.set('')
            messagebox.showerror(APP_TITLE, str(exc))
            return
        self.status_text.set('已提取到 {0}'.format(out_dir))
        self._open_in_explorer(out_dir)

    def _swap_paths(self):
        old_value = self._read_path(self.old_path)
        new_value = self._read_path(self.new_path)
        self.old_path.set(new_value)
        self.new_path.set(old_value)
        if old_value and new_value and self.tree_root is not None:
            self.compare()

    def _status_filter_key(self):
        label = self._status_combo.get()
        for key, text in STATUS_LABELS:
            if text == label:
                return key
        return 'all'

    def _filter_args(self):
        return {
            'diff_only': self.diff_only.get(),
            'status_filter': self._status_filter_key(),
            'query': (self.query.get() or '').strip(),
            'size_mode': self.size_mode.get() or diff.SIZE_RAW,
        }

    def _apply_sort(self):
        if self.tree_root is not None:
            diff.sort_children(
                self.tree_root, self.sort_column, self.sort_reverse,
                self.size_mode.get() or diff.SIZE_RAW)
        self._update_headings()

    def _update_summary(self):
        summary = self.summary
        if summary is None:
            return
        mode = self.size_mode.get()
        old_size = summary.old.value(mode)
        new_size = summary.new.value(mode)
        delta = new_size - old_size
        self.summary_text.set('旧 {0}    新 {1}    差异 {2}'.format(
            diff.format_size(old_size), diff.format_size(new_size), diff.format_diff(delta)))
        self._count_labels['added'].configure(text='新增 {0}'.format(summary.added))
        self._count_labels['removed'].configure(text='删除 {0}'.format(summary.removed))
        self._count_labels['increased'].configure(text='变大 {0}'.format(summary.increased))
        self._count_labels['decreased'].configure(text='变小 {0}'.format(summary.decreased))
        self._count_labels['unchanged'].configure(text='未变 {0}'.format(summary.unchanged))
        self._count_labels['files'].configure(
            text='文件 {0} → {1}'.format(summary.file_count_old, summary.file_count_new))

    def _sort_by(self, column):
        if self.sort_column == column:
            self.sort_reverse = not self.sort_reverse
        else:
            self.sort_column = column
            self.sort_reverse = column != 'name'
        self._apply_sort()
        self._refresh_tree()

    def _on_open(self, event):
        iid = self.tree.focus()
        if iid:
            self._open_ids.add(iid)

    def _on_close(self, event):
        iid = self.tree.focus()
        if not iid:
            return
        prefix = iid + '/'
        self._open_ids = set(
            item for item in self._open_ids
            if item != iid and not item.startswith(prefix))

    def _refresh_tree(self, expand_first=False):
        if self.tree_root is None:
            return
        filters = self._filter_args()
        yoo_meta = getattr(self, '_yoo_meta', (False, ''))
        self.summary = diff.make_summary(self.tree_root, filters['size_mode'])
        self.summary.yoo_remapped = yoo_meta[0]
        self.summary.yoo_error = yoo_meta[1]
        self._update_summary()

        previous_open = set(self._open_ids)
        for item in self.tree.get_children(''):
            self.tree.delete(item)
        for child in self.tree_root.children.values():
            self._insert_node('', child, filters)
        if expand_first:
            for iid in self.tree.get_children(''):
                self.tree.item(iid, open=True)
                self._open_ids.add(iid)
        else:
            restored = set()
            for iid in previous_open:
                if not self.tree.exists(iid):
                    continue
                parts = iid.split('/')
                for index in range(1, len(parts) + 1):
                    path = '/'.join(parts[:index])
                    if self.tree.exists(path):
                        self.tree.item(path, open=True)
                        restored.add(path)
            self._open_ids = restored

    def _insert_node(self, parent, node, filters):
        if not diff.node_visible(node, **filters):
            return
        mode = filters['size_mode']
        label = node.name + '/' if node.is_dir else node.name
        values = (
            diff.format_size(node.old.value(mode)),
            diff.format_size(node.new.value(mode)),
            diff.format_diff(node.delta(mode)),
        )
        self.tree.insert(
            parent, 'end', iid=node.path, text=label, values=values,
            tags=(node.status(mode),))
        if node.is_dir:
            child_filters = dict(filters)
            if diff._query_hit(node, filters['query']):
                child_filters['query'] = ''
            for child in node.children.values():
                self._insert_node(node.path, child, child_filters)

    def export_csv(self):
        if self.tree_root is None:
            messagebox.showwarning(APP_TITLE, '请先比较两个 APK/AAB。')
            return
        path = filedialog.asksaveasfilename(
            title='导出 CSV',
            defaultextension='.csv',
            filetypes=(('CSV', '*.csv'), ('All files', '*.*')))
        if not path:
            return
        rows = diff.flatten_rows(self.tree_root, **self._filter_args())
        fieldnames = [
            'Path', 'Type', 'Status', 'OldRaw', 'NewRaw', 'DeltaRaw',
            'OldCompressed', 'NewCompressed', 'DeltaCompressed',
        ]
        with open(path, 'w', encoding='utf-8-sig', newline='') as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            for row in rows:
                writer.writerow(row)
        self.status_text.set('已导出 {0}'.format(path))

    def compare(self):
        old_path = self._read_path(self.old_path)
        new_path = self._read_path(self.new_path)
        if not old_path or not new_path:
            messagebox.showwarning(APP_TITLE, '请先选择旧包和新包（APK 或 AAB）。')
            return
        self.status_text.set('正在比较...')
        self.root.update_idletasks()
        try:
            root, summary = diff.compare_archives(
                old_path, new_path, remap_yoo=self.remap_yoo.get(),
                size_mode=self.size_mode.get())
        except (diff.ArchiveError, OSError) as exc:
            self.status_text.set('')
            messagebox.showerror(APP_TITLE, str(exc))
            return
        self.tree_root = root
        self.summary = summary
        self._yoo_meta = (summary.yoo_remapped, summary.yoo_error)
        self.sort_column = 'name'
        self.sort_reverse = False
        self._open_ids = set()
        self._apply_sort()
        self._update_summary()
        self._refresh_tree(expand_first=True)
        note = ''
        if self.remap_yoo.get():
            if summary.yoo_remapped:
                dirs = []
                for package_dir in (summary.yoo_package_dir_old, summary.yoo_package_dir_new):
                    if package_dir and package_dir not in dirs:
                        dirs.append(package_dir)
                note = '已还原 YooAsset BundleName'
                if dirs:
                    note += '（{0}）'.format(' / '.join(dirs))
                note += '。'
                if len(dirs) > 1:
                    note += ' 旧/新包 YooAsset 目录名不同，路径未自动对齐。'
            elif summary.yoo_error:
                note = 'YooAsset 还原失败，已按原始路径对比：{0}'.format(summary.yoo_error)
        self.status_text.set(note)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    app_root = tk.Tk()
    # try:
    #     app_root.call('tk', 'scaling', 1.2)
    # except tk.TclError:
    #     pass
    app = AndroidAppSizeCompare(app_root)
    if len(argv) >= 2:
        app.old_path.set(os.path.abspath(diff.normalize_user_path(argv[0])))
        app.new_path.set(os.path.abspath(diff.normalize_user_path(argv[1])))
        app_root.after(200, app.compare)
    app_root.mainloop()
    return 0


if __name__ == '__main__':
    sys.exit(main())
