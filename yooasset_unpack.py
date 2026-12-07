#!/usr/bin/env python
# -*- coding: UTF-8 -*-
"""Unpack YooAsset HashName files from an AAB/APK/directory back to BundleName.

Supported manifests (unencrypted only):
- YooAsset 3.0.x: int32 FileVersion (2), raw binary `.bytes`.
- YooAsset 2.3.x: UTF8 FileVersion ("2.3.1"), `.bytes` may be gzip/zlib compressed.

Limitations:
- Custom manifest encryption or compression is not supported.
- An AAB only contains builtin first-package files. Full-package size compare
  should use dump/diff CSV, not the extracted files.
- Unity engine files under base/assets/bin/Data are not YooAsset bundles.
"""

from __future__ import print_function

import argparse
import csv
import json
import os
import sys
from collections import OrderedDict

_ROOT = os.path.dirname(os.path.abspath(__file__))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from libs.yooasset_manifest import (  # noqa: E402
    ManifestError,
    open_package_source,
)

def _ensure_dir(path):
    if path:
        os.makedirs(path, exist_ok=True)


def _write_text(path, content):
    _ensure_dir(os.path.dirname(path))
    with open(path, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write(content)


def _write_json(path, payload):
    _write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + '\n')


def _write_csv(path, fieldnames, rows):
    _ensure_dir(os.path.dirname(path) or '.')
    with open(path, 'w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def bundle_row(bundle, present=None):
    row = {
        'BundleName': bundle.bundle_name,
        'FileName': bundle.file_name,
        'FileHash': bundle.file_hash,
        'FileSize': bundle.file_size,
        'Encrypted': int(bundle.encrypted),
        'Tags': ';'.join(bundle.tags),
    }
    if present is not None:
        row['PresentInPackage'] = int(bool(present))
    return row


def asset_row(manifest, asset):
    bundle_name = ''
    if 0 <= asset.bundle_id < len(manifest.bundles):
        bundle_name = manifest.bundles[asset.bundle_id].bundle_name
    return {
        'AssetPath': asset.asset_path,
        'Address': asset.address,
        'BundleName': bundle_name,
        'BundleID': asset.bundle_id,
        'Tags': ';'.join(asset.tags),
    }


def mapping_payload(source, manifest, present_names):
    bundles = []
    for bundle in manifest.bundles:
        bundles.append({
            'bundleName': bundle.bundle_name,
            'fileName': bundle.file_name,
            'fileHash': bundle.file_hash,
            'fileSize': bundle.file_size,
            'encrypted': bundle.encrypted,
            'tags': list(bundle.tags),
            'present': bundle.file_name in present_names,
        })
    return {
        'packageName': manifest.package_name,
        'packageVersion': manifest.package_version,
        'packageNote': manifest.package_note,
        'fileNameStyle': manifest.style_name,
        'fileNameStyleValue': manifest.output_name_style,
        'manifestFileVersion': manifest.file_version,
        'buildPipeline': manifest.build_pipeline,
        'source': source.root,
        'packageDir': source.package_dir,
        'manifestFile': source.manifest_file,
        'assetCount': len(manifest.assets),
        'bundleCount': len(manifest.bundles),
        'presentCount': sum(1 for item in bundles if item['present']),
        'bundles': bundles,
    }


def dump_tables(out_dir, manifest, present_names):
    bundle_rows = [bundle_row(bundle, bundle.file_name in present_names) for bundle in manifest.bundles]
    asset_rows = [asset_row(manifest, asset) for asset in manifest.assets]
    bundles_csv = os.path.join(out_dir, 'bundles.csv')
    assets_csv = os.path.join(out_dir, 'assets.csv')
    _write_csv(
        bundles_csv,
        ['BundleName', 'FileName', 'FileHash', 'FileSize', 'Encrypted', 'Tags', 'PresentInPackage'],
        bundle_rows)
    _write_csv(
        assets_csv,
        ['AssetPath', 'Address', 'BundleName', 'BundleID', 'Tags'],
        asset_rows)
    return bundles_csv, assets_csv


def unpack_package(source_path, out_dir, package_name='', builtin_only=False, builtin_tag='builtin'):
    _ensure_dir(out_dir)
    with open_package_source(source_path, package_name) as source:
        manifest = source.load_manifest()
        present_names = set(source.list_files())
        file_map = manifest.bundle_by_file_name()
        selected = manifest.filter_bundles(builtin_only, builtin_tag)
        selected_files = set(bundle.file_name for bundle in selected)

        copied = []
        missing = []
        for bundle in selected:
            if bundle.file_name not in present_names:
                missing.append(bundle)
                continue
            dest = os.path.join(out_dir, bundle.bundle_name.replace('\\', os.sep).replace('/', os.sep))
            source.copy_file(bundle.file_name, dest)
            copied.append(bundle)

        unmapped = []
        for filename in sorted(present_names):
            if filename in selected_files:
                continue
            dest = os.path.join(out_dir, filename)
            source.copy_file(filename, dest)
            unmapped.append(filename)

        mapping_path = os.path.join(out_dir, 'mapping.json')
        unmapped_path = os.path.join(out_dir, 'unmapped.txt')
        _write_json(mapping_path, mapping_payload(source, manifest, present_names))
        _write_text(unmapped_path, '\n'.join(unmapped) + ('\n' if unmapped else ''))
        bundles_csv, assets_csv = dump_tables(out_dir, manifest, present_names)

        return {
            'source': source,
            'manifest': manifest,
            'copied': copied,
            'missing': missing,
            'unmapped': unmapped,
            'present_names': present_names,
            'mapping_path': mapping_path,
            'bundles_csv': bundles_csv,
            'assets_csv': assets_csv,
            'unmapped_path': unmapped_path,
        }


def dump_package(source_path, out_dir, package_name=''):
    _ensure_dir(out_dir)
    with open_package_source(source_path, package_name) as source:
        manifest = source.load_manifest()
        present_names = set(source.list_files())
        mapping_path = os.path.join(out_dir, 'mapping.json')
        _write_json(mapping_path, mapping_payload(source, manifest, present_names))
        bundles_csv, assets_csv = dump_tables(out_dir, manifest, present_names)
        return {
            'source': source,
            'manifest': manifest,
            'present_names': present_names,
            'mapping_path': mapping_path,
            'bundles_csv': bundles_csv,
            'assets_csv': assets_csv,
        }


def diff_manifests(old_manifest, new_manifest, builtin_only=False, builtin_tag='builtin'):
    old_map = OrderedDict(
        (bundle.bundle_name, bundle)
        for bundle in old_manifest.filter_bundles(builtin_only, builtin_tag))
    new_map = OrderedDict(
        (bundle.bundle_name, bundle)
        for bundle in new_manifest.filter_bundles(builtin_only, builtin_tag))
    names = sorted(set(old_map) | set(new_map))
    rows = []
    summary = {
        'added': 0, 'removed': 0, 'changed': 0, 'unchanged': 0,
        'added_bytes': 0, 'removed_bytes': 0, 'delta_bytes': 0,
    }
    for name in names:
        old_bundle = old_map.get(name)
        new_bundle = new_map.get(name)
        if old_bundle is None:
            change = 'added'
            delta = new_bundle.file_size
            summary['added'] += 1
            summary['added_bytes'] += new_bundle.file_size
            summary['delta_bytes'] += delta
        elif new_bundle is None:
            change = 'removed'
            delta = -old_bundle.file_size
            summary['removed'] += 1
            summary['removed_bytes'] += old_bundle.file_size
            summary['delta_bytes'] += delta
        elif old_bundle.file_hash != new_bundle.file_hash or old_bundle.file_size != new_bundle.file_size:
            change = 'changed'
            delta = new_bundle.file_size - old_bundle.file_size
            summary['changed'] += 1
            summary['delta_bytes'] += delta
        else:
            change = 'unchanged'
            delta = 0
            summary['unchanged'] += 1
        rows.append({
            'Change': change,
            'BundleName': name,
            'OldFileName': '' if old_bundle is None else old_bundle.file_name,
            'NewFileName': '' if new_bundle is None else new_bundle.file_name,
            'OldHash': '' if old_bundle is None else old_bundle.file_hash,
            'NewHash': '' if new_bundle is None else new_bundle.file_hash,
            'OldSize': 0 if old_bundle is None else old_bundle.file_size,
            'NewSize': 0 if new_bundle is None else new_bundle.file_size,
            'DeltaSize': delta,
            'OldTags': '' if old_bundle is None else ';'.join(old_bundle.tags),
            'NewTags': '' if new_bundle is None else ';'.join(new_bundle.tags),
        })
    return rows, summary


def diff_packages(old_path, new_path, out_path, package_name='', builtin_only=False,
                  builtin_tag='builtin', include_unchanged=False):
    with open_package_source(old_path, package_name) as old_source:
        old_manifest = old_source.load_manifest()
    with open_package_source(new_path, package_name) as new_source:
        new_manifest = new_source.load_manifest()

    rows, summary = diff_manifests(old_manifest, new_manifest, builtin_only, builtin_tag)
    if not include_unchanged:
        output_rows = [row for row in rows if row['Change'] != 'unchanged']
    else:
        output_rows = rows

    if out_path:
        if out_path.lower().endswith('.csv'):
            csv_path = out_path
            _ensure_dir(os.path.dirname(os.path.abspath(csv_path)))
        else:
            _ensure_dir(out_path)
            csv_path = os.path.join(out_path, 'diff.csv')
        _write_csv(
            csv_path,
            ['Change', 'BundleName', 'OldFileName', 'NewFileName', 'OldHash', 'NewHash',
             'OldSize', 'NewSize', 'DeltaSize', 'OldTags', 'NewTags'],
            output_rows)
        summary_path = os.path.splitext(csv_path)[0] + '.summary.json'
        _write_json(summary_path, {
            'oldPackage': old_manifest.package_name,
            'oldVersion': old_manifest.package_version,
            'oldStyle': old_manifest.style_name,
            'newPackage': new_manifest.package_name,
            'newVersion': new_manifest.package_version,
            'newStyle': new_manifest.style_name,
            'builtinOnly': builtin_only,
            'summary': summary,
        })
    else:
        csv_path = None
        summary_path = None

    return {
        'old_manifest': old_manifest,
        'new_manifest': new_manifest,
        'rows': output_rows,
        'summary': summary,
        'csv_path': csv_path,
        'summary_path': summary_path,
    }


def _print_manifest_brief(manifest, present_names=None, package_dir=''):
    present_count = None if present_names is None else sum(
        1 for bundle in manifest.bundles if bundle.file_name in present_names)
    print('package={0} version={1} style={2} fileVersion={3} assets={4} bundles={5}{6}{7}'.format(
        manifest.package_name,
        manifest.package_version,
        manifest.style_name,
        manifest.file_version,
        len(manifest.assets),
        len(manifest.bundles),
        '' if present_count is None else ' present={0}'.format(present_count),
        '' if not package_dir else ' dir={0}'.format(package_dir)))


def _cmd_unpack(args):
    result = unpack_package(
        args.source, args.output, args.package, args.builtin_only, args.builtin_tag)
    _print_manifest_brief(
        result['manifest'], result['present_names'], result['source'].package_dir)
    print('copied={0} missing={1} unmapped={2}'.format(
        len(result['copied']), len(result['missing']), len(result['unmapped'])))
    print('mapping={0}'.format(result['mapping_path']))
    print('bundles={0}'.format(result['bundles_csv']))
    print('assets={0}'.format(result['assets_csv']))
    if result['missing']:
        print('warning: {0} listed bundles are not packed in this source (usually remote update).'.format(
            len(result['missing'])))


def _cmd_dump(args):
    result = dump_package(args.source, args.output, args.package)
    _print_manifest_brief(
        result['manifest'], result['present_names'], result['source'].package_dir)
    print('mapping={0}'.format(result['mapping_path']))
    print('bundles={0}'.format(result['bundles_csv']))
    print('assets={0}'.format(result['assets_csv']))


def _cmd_diff(args):
    result = diff_packages(
        args.old, args.new, args.output, args.package, args.builtin_only,
        args.builtin_tag, args.include_unchanged)
    old_manifest = result['old_manifest']
    new_manifest = result['new_manifest']
    summary = result['summary']
    print('old: {0} {1} {2}'.format(old_manifest.package_name, old_manifest.package_version, old_manifest.style_name))
    print('new: {0} {1} {2}'.format(new_manifest.package_name, new_manifest.package_version, new_manifest.style_name))
    print('added={0} (+{1}) removed={2} (-{3}) changed={4} unchanged={5} delta={6}'.format(
        summary['added'], summary['added_bytes'],
        summary['removed'], summary['removed_bytes'],
        summary['changed'], summary['unchanged'],
        summary['delta_bytes']))
    if result['csv_path']:
        print('diff={0}'.format(result['csv_path']))


def _build_parser():
    parser = argparse.ArgumentParser(
        description='Restore YooAsset HashName files to BundleName for version compare.',
        epilog=(
            'Notes: the YooAsset folder name is detected from the package content '
            '(yoo, yooasset, BuiltinFiles or any custom YooFolderName), so the runtime '
            'PackageName_Version.bytes manifest already maps FileName to BundleName; the '
            'editor .report is not required. YooAsset 3.0.x (int FileVersion) and 2.3.x '
            '(string FileVersion, gzip/zlib compressed) manifests are supported. Encrypted '
            'or custom-processed manifests are rejected. AAB/APK files may contain only the '
            'bundles copied by the build\'s BundledCopyOption (often builtin first-package); '
            'use dump/diff to compare the full package listed in the manifest. Unity Data '
            'files are not YooAsset.'
        ))
    parser.add_argument(
        '--package', default='',
        help='YooAsset package name (default: auto-detect, prefers DefaultPackage)')
    parser.add_argument('--builtin-tag', default='builtin', help='First-package tag name')
    try:
        sub = parser.add_subparsers(dest='command', required=True)
    except TypeError:
        sub = parser.add_subparsers(dest='command')

    unpack = sub.add_parser('unpack', help='Extract files and rename HashName to BundleName')
    unpack.add_argument('source', help='AAB / APK / zip / YooAsset package directory')
    unpack.add_argument('-o', '--output', required=True, help='Output directory')
    unpack.add_argument('--builtin-only', action='store_true',
                        help='Only copy bundles tagged as builtin')
    unpack.set_defaults(func=_cmd_unpack)

    dump = sub.add_parser('dump', help='Export bundles.csv / assets.csv / mapping.json')
    dump.add_argument('source', help='AAB / APK / zip / YooAsset package directory')
    dump.add_argument('-o', '--output', required=True, help='Output directory')
    dump.set_defaults(func=_cmd_dump)

    diff = sub.add_parser('diff', help='Compare two packages by BundleName')
    diff.add_argument('old', help='Old AAB / APK / zip / directory')
    diff.add_argument('new', help='New AAB / APK / zip / directory')
    diff.add_argument('-o', '--output', required=True, help='Output CSV path or directory')
    diff.add_argument('--builtin-only', action='store_true',
                      help='Only compare bundles tagged as builtin')
    diff.add_argument('--include-unchanged', action='store_true',
                      help='Include unchanged bundles in the CSV')
    diff.set_defaults(func=_cmd_diff)
    return parser


def main(argv=None):
    parser = _build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, 'func', None):
        parser.print_help()
        return 2
    try:
        args.func(args)
    except ManifestError as exc:
        print('error: {0}'.format(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
