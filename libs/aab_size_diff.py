#!/usr/bin/env python
# -*- coding: UTF-8 -*-
"""Compare two AAB/APK/zip archives by path, with directory size rollup."""

from __future__ import print_function

import os
import zipfile
from collections import OrderedDict

from libs.yooasset_manifest import (
    ManifestError,
    decode_zip_filename,
    normalize_user_path,
    normalize_zip_path,
    open_package_source,
)

STATUS_ADDED = 'added'
STATUS_REMOVED = 'removed'
STATUS_INCREASED = 'increased'
STATUS_DECREASED = 'decreased'
STATUS_UNCHANGED = 'unchanged'

SIZE_RAW = 'raw'
SIZE_COMPRESSED = 'compressed'


class ArchiveError(ValueError):
    """Archive is missing or not a zip."""


class FileSizes(object):
    def __init__(self, raw=0, compressed=0):
        self.raw = int(raw)
        self.compressed = int(compressed)

    def add(self, other):
        self.raw += other.raw
        self.compressed += other.compressed

    def value(self, size_mode):
        if size_mode == SIZE_COMPRESSED:
            return self.compressed
        return self.raw


class Node(object):
    def __init__(self, name, path, is_dir):
        self.name = name
        self.path = path
        self.is_dir = is_dir
        self.old = FileSizes()
        self.new = FileSizes()
        self.children = OrderedDict()
        self.in_old = False
        self.in_new = False

    def delta(self, size_mode):
        return self.new.value(size_mode) - self.old.value(size_mode)

    def status(self, size_mode=SIZE_RAW):
        old_value = self.old.value(size_mode)
        new_value = self.new.value(size_mode)
        if not self.in_old and self.in_new:
            return STATUS_ADDED
        if self.in_old and not self.in_new:
            return STATUS_REMOVED
        if new_value > old_value:
            return STATUS_INCREASED
        if new_value < old_value:
            return STATUS_DECREASED
        return STATUS_UNCHANGED


class Summary(object):
    def __init__(self):
        self.old = FileSizes()
        self.new = FileSizes()
        self.file_count_old = 0
        self.file_count_new = 0
        self.added = 0
        self.removed = 0
        self.increased = 0
        self.decreased = 0
        self.unchanged = 0
        self.added_raw = 0
        self.removed_raw = 0
        self.yoo_remapped = False
        self.yoo_error = ''
        self.yoo_package_dir_old = ''
        self.yoo_package_dir_new = ''

    def delta_raw(self):
        return self.new.raw - self.old.raw

    def delta_compressed(self):
        return self.new.compressed - self.old.compressed


def format_size(num):
    if num is None:
        return '-'
    negative = num < 0
    value = float(abs(int(num)))
    units = ('B', 'KB', 'MB', 'GB', 'TB')
    unit = 'B'
    for unit in units:
        if value < 1024.0 or unit == units[-1]:
            break
        value /= 1024.0
    if unit == 'B':
        text = '{0} B'.format(abs(int(num)))
    elif value >= 100:
        text = '{0:.0f} {1}'.format(value, unit)
    else:
        text = '{0:.1f} {1}'.format(value, unit)
    if negative:
        return '-' + text
    return text


def format_diff(num):
    if num == 0:
        return '0 B'
    text = format_size(num)
    if num > 0:
        return '+' + text
    return text


def list_zip_entries(path):
    path = normalize_user_path(path)
    if not path or not os.path.isfile(path):
        raise ArchiveError('Archive not found: {0}'.format(path))
    if not zipfile.is_zipfile(path):
        raise ArchiveError('Not a zip/AAB/APK: {0}'.format(path))
    entries = OrderedDict()
    with zipfile.ZipFile(path, 'r') as archive:
        for info in archive.infolist():
            name = normalize_zip_path(decode_zip_filename(info.filename, info.flag_bits))
            if not name or name.endswith('/'):
                continue
            sizes = FileSizes(info.file_size, info.compress_size)
            if name in entries:
                entries[name].add(sizes)
            else:
                entries[name] = sizes
    return entries


def _yoo_name_map(archive_path):
    with open_package_source(archive_path) as source:
        manifest = source.load_manifest()
        package_dir = normalize_zip_path(source.package_dir)
        mapping = OrderedDict(
            (bundle.file_name, bundle.bundle_name) for bundle in manifest.bundles)
        return package_dir, mapping


def remap_yoo_entries(entries, archive_path):
    """Replace YooAsset HashName files with BundleName.

    Returns ``(entries, error, package_dir)``; ``package_dir`` is the detected
    YooAsset package directory inside the archive ('' when detection failed).
    """
    try:
        package_dir, mapping = _yoo_name_map(archive_path)
    except (ManifestError, OSError, KeyError, ValueError) as exc:
        return entries, str(exc), ''
    if not mapping:
        return entries, '', package_dir

    prefix = package_dir.rstrip('/') + '/' if package_dir else ''
    remapped = OrderedDict()
    for path, sizes in entries.items():
        logical = path
        if prefix and path.startswith(prefix):
            name = path[len(prefix):]
            if name in mapping and '/' not in name:
                logical = prefix + mapping[name]
        if logical in remapped:
            remapped[logical].add(sizes)
        else:
            remapped[logical] = FileSizes(sizes.raw, sizes.compressed)
    return remapped, '', package_dir


def _ensure_child(parent, name, is_dir):
    if name in parent.children:
        child = parent.children[name]
        if is_dir:
            child.is_dir = True
        return child
    path = name if not parent.path else parent.path + '/' + name
    child = Node(name, path, is_dir)
    parent.children[name] = child
    return child


def _place_file(root, path, sizes, side):
    segments = [part for part in path.split('/') if part]
    if not segments:
        return
    node = root
    for index, name in enumerate(segments):
        is_last = index == len(segments) - 1
        node = _ensure_child(node, name, not is_last)
        if not is_last:
            node.is_dir = True
    if side == 'old':
        node.old.add(sizes)
        node.in_old = True
    else:
        node.new.add(sizes)
        node.in_new = True


def _rollup(node):
    if not node.is_dir:
        return
    node.old = FileSizes()
    node.new = FileSizes()
    node.in_old = False
    node.in_new = False
    for child in node.children.values():
        _rollup(child)
        node.old.add(child.old)
        node.new.add(child.new)
        node.in_old = node.in_old or child.in_old
        node.in_new = node.in_new or child.in_new


def _summarize_files(node, summary, size_mode=SIZE_RAW):
    if not node.is_dir:
        if node.in_old:
            summary.file_count_old += 1
            summary.old.add(node.old)
        if node.in_new:
            summary.file_count_new += 1
            summary.new.add(node.new)
        status = node.status(size_mode)
        if status == STATUS_ADDED:
            summary.added += 1
            summary.added_raw += node.new.raw
        elif status == STATUS_REMOVED:
            summary.removed += 1
            summary.removed_raw += node.old.raw
        elif status == STATUS_INCREASED:
            summary.increased += 1
        elif status == STATUS_DECREASED:
            summary.decreased += 1
        else:
            summary.unchanged += 1
        return
    for child in node.children.values():
        _summarize_files(child, summary, size_mode)


def build_tree(old_entries, new_entries):
    root = Node('', '', True)
    for path, sizes in old_entries.items():
        _place_file(root, path, sizes, 'old')
    for path, sizes in new_entries.items():
        _place_file(root, path, sizes, 'new')
    _rollup(root)
    return root


def make_summary(root, size_mode=SIZE_RAW):
    summary = Summary()
    _summarize_files(root, summary, size_mode)
    return summary


def compare_archives(old_path, new_path, remap_yoo=True, size_mode=SIZE_RAW):
    old_path = normalize_user_path(old_path)
    new_path = normalize_user_path(new_path)
    old_entries = list_zip_entries(old_path)
    new_entries = list_zip_entries(new_path)
    summary = Summary()
    if remap_yoo:
        old_entries, old_error, old_dir = remap_yoo_entries(old_entries, old_path)
        new_entries, new_error, new_dir = remap_yoo_entries(new_entries, new_path)
        summary.yoo_remapped = not old_error and not new_error
        summary.yoo_error = old_error or new_error
        summary.yoo_package_dir_old = old_dir
        summary.yoo_package_dir_new = new_dir
        if old_error and new_error and old_error != new_error:
            summary.yoo_error = 'old: {0}; new: {1}'.format(old_error, new_error)
    root = build_tree(old_entries, new_entries)
    _summarize_files(root, summary, size_mode)
    return root, summary


def node_matches(node, query):
    if not query:
        return True
    needle = query.lower()
    if needle in node.name.lower() or needle in node.path.lower():
        return True
    if node.is_dir:
        for child in node.children.values():
            if node_matches(child, query):
                return True
    return False


def _query_hit(node, query):
    if not query:
        return True
    needle = query.lower()
    return needle in node.name.lower() or needle in node.path.lower()


def node_visible(node, diff_only=False, status_filter='all', query='', size_mode=SIZE_RAW):
    if node.is_dir:
        if query and not node_matches(node, query):
            return False
        child_query = '' if _query_hit(node, query) else query
        for child in node.children.values():
            if node_visible(child, diff_only, status_filter, child_query, size_mode):
                return True
        return False
    if query and not _query_hit(node, query):
        return False
    status = node.status(size_mode)
    if diff_only and status == STATUS_UNCHANGED:
        return False
    if status_filter not in ('', 'all') and status != status_filter:
        return False
    return True


def iter_visible(node, diff_only=False, status_filter='all', query='', size_mode=SIZE_RAW):
    if not node.path:
        for child in node.children.values():
            if node_visible(child, diff_only, status_filter, query, size_mode):
                for item in iter_visible(child, diff_only, status_filter, query, size_mode):
                    yield item
        return
    if not node_visible(node, diff_only, status_filter, query, size_mode):
        return
    yield node
    if node.is_dir:
        child_query = '' if _query_hit(node, query) else query
        for child in node.children.values():
            if node_visible(child, diff_only, status_filter, child_query, size_mode):
                for item in iter_visible(child, diff_only, status_filter, child_query, size_mode):
                    yield item


def sort_children(node, column, reverse, size_mode=SIZE_RAW):
    items = list(node.children.items())

    def key(item):
        child = item[1]
        dir_rank = 0 if child.is_dir else 1
        if column == 'name':
            return (dir_rank, child.name.lower())
        if column == 'old':
            return (child.old.value(size_mode), child.name.lower())
        if column == 'new':
            return (child.new.value(size_mode), child.name.lower())
        if column == 'diff':
            return (child.delta(size_mode), child.name.lower())
        return (dir_rank, child.name.lower())

    items.sort(key=key, reverse=reverse)
    node.children = OrderedDict(items)
    for child in node.children.values():
        if child.is_dir:
            sort_children(child, column, reverse, size_mode)


def flatten_rows(node, diff_only=False, status_filter='all', query='', size_mode=SIZE_RAW):
    rows = []
    for item in iter_visible(node, diff_only, status_filter, query, size_mode):
        rows.append({
            'Path': item.path,
            'Type': 'dir' if item.is_dir else 'file',
            'Status': item.status(size_mode),
            'OldRaw': item.old.raw,
            'NewRaw': item.new.raw,
            'DeltaRaw': item.new.raw - item.old.raw,
            'OldCompressed': item.old.compressed,
            'NewCompressed': item.new.compressed,
            'DeltaCompressed': item.new.compressed - item.old.compressed,
        })
    return rows
