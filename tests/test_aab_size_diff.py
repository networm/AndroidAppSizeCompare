#!/usr/bin/env python
# -*- coding: UTF-8 -*-

from __future__ import print_function

import gzip
import os
import sys
import tempfile
import unittest
import zipfile

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from libs import aab_size_diff as diff  # noqa: E402
from libs.yooasset_manifest import (  # noqa: E402
    FILE_VERSION_2X,
    STYLE_BUNDLE_NAME_HASH_NAME,
    STYLE_HASH_NAME,
    PackageAsset,
    PackageBundle,
    PackageManifest,
    decode_zip_filename,
    get_bundle_file_name,
    serialize_manifest,
)


def _hash(seed):
    return '{0:032x}'.format(int(seed))[-32:]


def _bundle(name, seed, size, tags, style):
    file_hash = _hash(seed)
    return PackageBundle(
        bundle_name=name,
        unity_crc=1,
        file_hash=file_hash,
        file_crc=2,
        file_size=size,
        encrypted=False,
        tags=tags,
        dependent_bundle_ids=(),
        file_name=get_bundle_file_name(style, name, file_hash),
    )


def _manifest(style, version, configs_size):
    manifest = PackageManifest()
    manifest.enable_addressable = True
    manifest.output_name_style = style
    manifest.build_bundle_type = 2
    manifest.build_pipeline = 'ScriptableBuildPipeline'
    manifest.package_name = 'DefaultPackage'
    manifest.package_version = version
    manifest.bundles = [
        _bundle('defaultpackage_configs.bundle', 11, configs_size, ('builtin',), style),
        _bundle('defaultpackage_fonts.bundle', 22, 50, ('builtin',), style),
    ]
    manifest.assets = [
        PackageAsset('cfg', 'Assets/GameMain/Configs/ABTest.json', '', 0, (), ('builtin',)),
    ]
    return manifest


def _write_zip(path, files):
    with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)


def _write_zip_utf8_without_flag(path, files):
    original = zipfile.ZipInfo._encodeFilenameFlags

    def encode(self):
        try:
            return self.filename.encode('ascii'), self.flag_bits & ~0x800
        except UnicodeEncodeError:
            return self.filename.encode('utf-8'), self.flag_bits & ~0x800

    zipfile.ZipInfo._encodeFilenameFlags = encode
    try:
        _write_zip(path, files)
    finally:
        zipfile.ZipInfo._encodeFilenameFlags = original


def _write_aab(path, manifest, extra=None, folder='yoo', compress_manifest=False):
    payload = serialize_manifest(manifest)
    if compress_manifest:
        payload = gzip.compress(payload, mtime=0)
    files = {
        'base/assets/bin/Data/data.unity3d': b'unity-data-xxxxxxxx',
        'base/assets/{0}/{1}/{1}.version'.format(folder, manifest.package_name):
            manifest.package_version.encode('utf-8'),
        'base/assets/{0}/{1}/{1}_{2}.bytes'.format(
            folder, manifest.package_name, manifest.package_version): payload,
    }
    root = 'base/assets/{0}/{1}/'.format(folder, manifest.package_name)
    for bundle in manifest.bundles:
        files[root + bundle.file_name] = ('body-' + bundle.bundle_name).encode('utf-8')
    files.update(extra or {})
    _write_zip(path, files)


class ZipNameDecodeTests(unittest.TestCase):
    def test_cp437_mojibake_becomes_utf8(self):
        chinese = '背景光'
        garbled = chinese.encode('utf-8').decode('cp437')
        self.assertNotEqual(garbled, chinese)
        self.assertEqual(decode_zip_filename(garbled, 0), chinese)
        self.assertEqual(decode_zip_filename(chinese, 0x800), chinese)

    def test_list_zip_entries_decodes_aab_utf8_names(self):
        chinese_name = 'base/assets/yoo/DefaultPackage/defaultpackage_houyuan_背景光.bundle'
        with tempfile.TemporaryDirectory() as temp:
            path = os.path.join(temp, 'app.aab')
            _write_zip_utf8_without_flag(path, {chinese_name: b'body'})
            with zipfile.ZipFile(path, 'r') as archive:
                stored = archive.infolist()[0].filename
            self.assertNotIn('背景光', stored)
            entries = diff.list_zip_entries(path)
            self.assertIn(chinese_name, entries)


class UserPathTests(unittest.TestCase):
    def test_normalize_windows_copy_as_path_quotes(self):
        self.assertEqual(diff.normalize_user_path('"D:\\pkg\\old.aab"'), 'D:\\pkg\\old.aab')
        self.assertEqual(diff.normalize_user_path("  'D:\\pkg\\new.apk'  "), 'D:\\pkg\\new.apk')
        self.assertEqual(diff.normalize_user_path('  " D:\\pkg\\old.aab "  '), 'D:\\pkg\\old.aab')
        self.assertEqual(diff.normalize_user_path('""D:\\pkg\\old.aab""'), 'D:\\pkg\\old.aab')
        self.assertEqual(diff.normalize_user_path('D:\\pkg\\old.aab'), 'D:\\pkg\\old.aab')
        self.assertEqual(diff.normalize_user_path('"D:\\pkg\\old.aab'), '"D:\\pkg\\old.aab')
        self.assertEqual(diff.normalize_user_path('""'), '')
        self.assertEqual(diff.normalize_user_path(None), '')

    def test_compare_archives_accepts_quoted_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            old_zip = os.path.join(temp, 'old.zip')
            new_zip = os.path.join(temp, 'new.zip')
            _write_zip(old_zip, {'keep.bin': b'aa'})
            _write_zip(new_zip, {'keep.bin': b'bbbb'})
            root, summary = diff.compare_archives(
                '"{0}"'.format(old_zip), "'{0}'".format(new_zip), remap_yoo=False)
            self.assertEqual(root.children['keep.bin'].status(), diff.STATUS_INCREASED)
            self.assertEqual(summary.increased, 1)


class FormatTests(unittest.TestCase):
    def test_format_size_and_diff(self):
        self.assertEqual(diff.format_size(0), '0 B')
        self.assertEqual(diff.format_size(512), '512 B')
        self.assertTrue(diff.format_size(2048).endswith('KB'))
        self.assertEqual(diff.format_diff(0), '0 B')
        self.assertTrue(diff.format_diff(100).startswith('+'))
        self.assertTrue(diff.format_diff(-100).startswith('-'))


class DirectoryRollupTests(unittest.TestCase):
    def test_directory_sums_and_file_status(self):
        with tempfile.TemporaryDirectory() as temp:
            old_zip = os.path.join(temp, 'old.zip')
            new_zip = os.path.join(temp, 'new.zip')
            _write_zip(old_zip, {
                'base/keep.bin': b'12345',
                'base/gone.bin': b'xxxx',
                'base/dir/a.bin': b'aa',
            })
            _write_zip(new_zip, {
                'base/keep.bin': b'12345678',
                'base/new.bin': b'yyyyyy',
                'base/dir/a.bin': b'aa',
            })
            root, summary = diff.compare_archives(old_zip, new_zip, remap_yoo=False)
            self.assertEqual(root.old.raw, 5 + 4 + 2)
            self.assertEqual(root.new.raw, 8 + 6 + 2)
            self.assertEqual(summary.added, 1)
            self.assertEqual(summary.removed, 1)
            self.assertEqual(summary.increased, 1)
            self.assertEqual(summary.unchanged, 1)
            base = root.children['base']
            self.assertEqual(base.old.raw, root.old.raw)
            self.assertEqual(base.new.raw, root.new.raw)
            keep = base.children['keep.bin']
            self.assertEqual(keep.status(), diff.STATUS_INCREASED)
            self.assertEqual(base.children['gone.bin'].status(), diff.STATUS_REMOVED)
            self.assertEqual(base.children['new.bin'].status(), diff.STATUS_ADDED)
            self.assertEqual(base.children['dir'].old.raw, 2)
            self.assertEqual(base.children['dir'].new.raw, 2)

    def test_compressed_size_differs_from_raw(self):
        with tempfile.TemporaryDirectory() as temp:
            old_zip = os.path.join(temp, 'old.zip')
            new_zip = os.path.join(temp, 'new.zip')
            payload = b'a' * 2048
            _write_zip(old_zip, {'file.bin': payload})
            _write_zip(new_zip, {'file.bin': payload + b'bbbb'})
            root, summary = diff.compare_archives(old_zip, new_zip, remap_yoo=False)
            node = root.children['file.bin']
            self.assertEqual(node.old.raw, len(payload))
            self.assertLess(node.old.compressed, node.old.raw)
            self.assertEqual(summary.new.raw - summary.old.raw, 4)
            compressed_summary = diff.make_summary(root, diff.SIZE_COMPRESSED)
            self.assertEqual(compressed_summary.increased, 1)
            self.assertNotEqual(node.delta(diff.SIZE_COMPRESSED), node.delta(diff.SIZE_RAW))


class YooRemapTests(unittest.TestCase):
    def test_hash_name_aligns_to_bundle_name(self):
        with tempfile.TemporaryDirectory() as temp:
            old_aab = os.path.join(temp, 'old.aab')
            new_aab = os.path.join(temp, 'new.aab')
            _write_aab(old_aab, _manifest(STYLE_HASH_NAME, '2026-01-01-00-00-00', 100))
            _write_aab(new_aab, _manifest(STYLE_BUNDLE_NAME_HASH_NAME, '2026-02-02-00-00-00', 120))
            raw_root, raw_summary = diff.compare_archives(old_aab, new_aab, remap_yoo=False)
            yoo_dir = raw_root.children['base'].children['assets'].children['yoo'].children['DefaultPackage']
            raw_names = set(yoo_dir.children)
            self.assertFalse(raw_summary.yoo_remapped)
            self.assertNotIn('defaultpackage_configs.bundle', raw_names)
            self.assertTrue(any(name.endswith('.bundle') and name.startswith('0') for name in raw_names))
            self.assertGreater(raw_summary.added, 0)
            self.assertGreater(raw_summary.removed, 0)

            mapped_root, mapped_summary = diff.compare_archives(old_aab, new_aab, remap_yoo=True)
            self.assertTrue(mapped_summary.yoo_remapped)
            mapped_dir = mapped_root.children['base'].children['assets'].children['yoo'].children['DefaultPackage']
            self.assertIn('defaultpackage_configs.bundle', mapped_dir.children)
            self.assertIn('defaultpackage_fonts.bundle', mapped_dir.children)
            configs = mapped_dir.children['defaultpackage_configs.bundle']
            self.assertTrue(configs.in_old and configs.in_new)
            self.assertEqual(configs.status(), diff.STATUS_UNCHANGED)
            self.assertEqual(
                mapped_dir.old.raw,
                sum(child.old.raw for child in mapped_dir.children.values()))

    def test_remap_with_custom_yoo_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            old_aab = os.path.join(temp, 'old.aab')
            new_aab = os.path.join(temp, 'new.aab')
            _write_aab(old_aab, _manifest(STYLE_HASH_NAME, '2026-01-01-00-00-00', 100),
                       folder='yooasset')
            _write_aab(new_aab, _manifest(STYLE_BUNDLE_NAME_HASH_NAME, '2026-02-02-00-00-00', 120),
                       folder='yooasset')
            root, summary = diff.compare_archives(old_aab, new_aab, remap_yoo=True)
            self.assertTrue(summary.yoo_remapped)
            self.assertEqual(summary.yoo_package_dir_old, 'base/assets/yooasset/DefaultPackage')
            self.assertEqual(summary.yoo_package_dir_new, 'base/assets/yooasset/DefaultPackage')
            yoo_dir = root.children['base'].children['assets'].children['yooasset'].children['DefaultPackage']
            self.assertIn('defaultpackage_configs.bundle', yoo_dir.children)
            self.assertEqual(
                yoo_dir.children['defaultpackage_configs.bundle'].status(), diff.STATUS_UNCHANGED)

    def test_remap_legacy_manifest_format(self):
        old_manifest = _manifest(STYLE_HASH_NAME, 'V202612012102', 100)
        new_manifest = _manifest(STYLE_HASH_NAME, 'V202612012103', 120)
        for manifest in (old_manifest, new_manifest):
            manifest.file_version = FILE_VERSION_2X
            manifest.package_name = 'P1'
            for bundle in manifest.bundles:
                bundle.file_crc = '02295769'
        with tempfile.TemporaryDirectory() as temp:
            old_apk = os.path.join(temp, 'old.apk')
            new_apk = os.path.join(temp, 'new.apk')
            _write_aab(old_apk, old_manifest, folder='BuiltinFiles', compress_manifest=True)
            _write_aab(new_apk, new_manifest, folder='BuiltinFiles', compress_manifest=True)
            root, summary = diff.compare_archives(old_apk, new_apk, remap_yoo=True)
            self.assertTrue(summary.yoo_remapped)
            self.assertEqual(summary.yoo_package_dir_old, 'base/assets/BuiltinFiles/P1')
            self.assertEqual(summary.yoo_package_dir_new, 'base/assets/BuiltinFiles/P1')
            yoo_dir = root.children['base'].children['assets'].children['BuiltinFiles'].children['P1']
            self.assertIn('defaultpackage_configs.bundle', yoo_dir.children)
            configs = yoo_dir.children['defaultpackage_configs.bundle']
            self.assertTrue(configs.in_old and configs.in_new)
            self.assertEqual(configs.status(), diff.STATUS_UNCHANGED)

    def test_remap_reports_different_folder_names(self):
        with tempfile.TemporaryDirectory() as temp:
            old_aab = os.path.join(temp, 'old.aab')
            new_aab = os.path.join(temp, 'new.aab')
            _write_aab(old_aab, _manifest(STYLE_HASH_NAME, '2026-01-01-00-00-00', 100),
                       folder='yoo')
            _write_aab(new_aab, _manifest(STYLE_HASH_NAME, '2026-02-02-00-00-00', 100),
                       folder='yooasset')
            root, summary = diff.compare_archives(old_aab, new_aab, remap_yoo=True)
            self.assertTrue(summary.yoo_remapped)
            self.assertEqual(summary.yoo_package_dir_old, 'base/assets/yoo/DefaultPackage')
            self.assertEqual(summary.yoo_package_dir_new, 'base/assets/yooasset/DefaultPackage')
            assets_node = root.children['base'].children['assets']
            self.assertIn('yoo', assets_node.children)
            self.assertIn('yooasset', assets_node.children)

    def test_chinese_bundle_name_remaps_from_garbled_zip(self):
        bundle_name = 'defaultpackage_share_assets_gamemain_art_houyuan_背景光.bundle'
        with tempfile.TemporaryDirectory() as temp:
            old_aab = os.path.join(temp, 'old.aab')
            new_aab = os.path.join(temp, 'new.aab')
            old_manifest = _manifest(STYLE_HASH_NAME, '2026-01-01-00-00-00', 100)
            new_manifest = _manifest(STYLE_BUNDLE_NAME_HASH_NAME, '2026-02-02-00-00-00', 120)
            old_manifest.bundles.append(
                _bundle(bundle_name, 33, 40, ('builtin',), STYLE_HASH_NAME))
            new_manifest.bundles.append(
                _bundle(bundle_name, 33, 40, ('builtin',), STYLE_BUNDLE_NAME_HASH_NAME))
            payload_old = serialize_manifest(old_manifest)
            payload_new = serialize_manifest(new_manifest)
            old_files = {
                'base/assets/yoo/DefaultPackage/DefaultPackage.version':
                    old_manifest.package_version.encode('utf-8'),
                'base/assets/yoo/DefaultPackage/DefaultPackage_{0}.bytes'.format(
                    old_manifest.package_version): payload_old,
            }
            new_files = {
                'base/assets/yoo/DefaultPackage/DefaultPackage.version':
                    new_manifest.package_version.encode('utf-8'),
                'base/assets/yoo/DefaultPackage/DefaultPackage_{0}.bytes'.format(
                    new_manifest.package_version): payload_new,
            }
            for bundle in old_manifest.bundles:
                old_files['base/assets/yoo/DefaultPackage/' + bundle.file_name] = b'old'
            for bundle in new_manifest.bundles:
                new_files['base/assets/yoo/DefaultPackage/' + bundle.file_name] = b'new!'
            _write_zip_utf8_without_flag(old_aab, old_files)
            _write_zip_utf8_without_flag(new_aab, new_files)
            root, summary = diff.compare_archives(old_aab, new_aab, remap_yoo=True)
            self.assertTrue(summary.yoo_remapped)
            yoo_dir = root.children['base'].children['assets'].children['yoo'].children['DefaultPackage']
            self.assertIn(bundle_name, yoo_dir.children)
            node = yoo_dir.children[bundle_name]
            self.assertTrue(node.in_old and node.in_new)
            self.assertEqual(node.status(), diff.STATUS_INCREASED)

    def test_visible_filter_hides_unchanged_files(self):
        with tempfile.TemporaryDirectory() as temp:
            old_zip = os.path.join(temp, 'old.zip')
            new_zip = os.path.join(temp, 'new.zip')
            _write_zip(old_zip, {'keep.bin': b'aa', 'old.bin': b'bb'})
            _write_zip(new_zip, {'keep.bin': b'aa', 'new.bin': b'cc'})
            root, _summary = diff.compare_archives(old_zip, new_zip, remap_yoo=False)
            visible = [node.path for node in diff.iter_visible(root, diff_only=True)]
            self.assertIn('old.bin', visible)
            self.assertIn('new.bin', visible)
            self.assertNotIn('keep.bin', visible)
            added_only = [node.path for node in diff.iter_visible(root, status_filter=diff.STATUS_ADDED)]
            self.assertEqual(added_only, ['new.bin'])
            rows = diff.flatten_rows(root, diff_only=True)
            paths = [row['Path'] for row in rows]
            self.assertIn('old.bin', paths)
            self.assertNotIn('keep.bin', paths)

    def test_remap_failure_keeps_original_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            old_zip = os.path.join(temp, 'old.zip')
            new_zip = os.path.join(temp, 'new.zip')
            _write_zip(old_zip, {'plain.bin': b'aa'})
            _write_zip(new_zip, {'plain.bin': b'bbbb'})
            root, summary = diff.compare_archives(old_zip, new_zip, remap_yoo=True)
            self.assertFalse(summary.yoo_remapped)
            self.assertTrue(summary.yoo_error)
            self.assertIn('plain.bin', root.children)
            self.assertEqual(root.children['plain.bin'].status(), diff.STATUS_INCREASED)

    def test_missing_archive_raises(self):
        with self.assertRaises(diff.ArchiveError):
            diff.list_zip_entries(os.path.join('no-such-dir', 'missing.aab'))


if __name__ == '__main__':
    unittest.main()
