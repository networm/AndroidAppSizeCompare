#!/usr/bin/env python
# -*- coding: UTF-8 -*-

from __future__ import print_function

import json
import os
import sys
import tempfile
import unittest
import zipfile

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from libs.yooasset_manifest import (  # noqa: E402
    FILE_MAGIC,
    STYLE_BUNDLE_NAME,
    STYLE_BUNDLE_NAME_HASH_NAME,
    STYLE_HASH_NAME,
    ManifestError,
    PackageAsset,
    PackageBundle,
    PackageManifest,
    get_bundle_file_name,
    open_package_source,
    parse_manifest,
    serialize_manifest,
)
import yooasset_unpack  # noqa: E402

WINDOWS_ARTIFACTS = os.path.abspath(os.path.join(
    _ROOT, '..', '..', '..', 'Artifacts', 'AssetBundles', 'Full', 'Windows'))
WINDOWS_BYTES = os.path.join(
    WINDOWS_ARTIFACTS, 'DefaultPackage_2026-08-24-18-43-42.bytes')
WINDOWS_REPORT = os.path.join(
    WINDOWS_ARTIFACTS, 'DefaultPackage_2026-08-24-18-43-42.report')

AAB_DIR = r'D:\Issues\20261023-Nova-Android-Size'
AAB_DEV = os.path.join(
    AAB_DIR, 'Nova-Android-dev-20261023-175254-2f186ce19356-24771-1.5.0.aab')
AAB_QA = os.path.join(
    AAB_DIR, 'Nova-Android-qa-20261023-171043-f0903b5554fc-24769-1.4.0.aab')
AAB_PRO = os.path.join(
    AAB_DIR, 'Nova-Android-pro-20260929-194632-4f570b7e8ed0-24630-1.3.2-pro.aab')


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


def _build_manifest(style=STYLE_HASH_NAME, include_guid=False, addressable=True):
    manifest = PackageManifest()
    manifest.enable_addressable = addressable
    manifest.include_asset_guid = include_guid
    manifest.output_name_style = style
    manifest.build_bundle_type = 2
    manifest.build_pipeline = 'ScriptableBuildPipeline'
    manifest.package_name = 'DefaultPackage'
    manifest.package_version = '2026-01-02-03-04-05'
    manifest.package_note = 'test'
    manifest.bundles = [
        _bundle('defaultpackage_configs.bundle', 11, 100, ('builtin',), style),
        _bundle('defaultpackage_update_map.bundle', 22, 250, ('update',), style),
        _bundle('rawfile', 33, 8, ('builtin',), style),
    ]
    guid = _hash(99) if include_guid else ''
    manifest.assets = [
        PackageAsset('cfg', 'Assets/GameMain/Configs/ABTest.json', guid, 0, (), ('builtin',)),
        PackageAsset('map', 'Assets/GameMain/Map/a.prefab', guid, 1, (0,), ('update',)),
    ]
    return manifest


def _write_fake_aab(path, manifest, extra_files=None):
    payload = serialize_manifest(manifest)
    with zipfile.ZipFile(path, 'w') as archive:
        root = 'base/assets/yoo/{0}/'.format(manifest.package_name)
        archive.writestr(root + '{0}.version'.format(manifest.package_name),
                         manifest.package_version.encode('utf-8'))
        archive.writestr(
            root + '{0}_{1}.bytes'.format(manifest.package_name, manifest.package_version),
            payload)
        archive.writestr(root + 'BuiltinCatalog.json', b'{"ok":true}')
        for bundle in manifest.bundles:
            archive.writestr(root + bundle.file_name, ('body-' + bundle.bundle_name).encode('utf-8'))
        for name, data in (extra_files or {}).items():
            archive.writestr(root + name, data)


class FileNameStyleTests(unittest.TestCase):
    def test_hash_name(self):
        self.assertEqual(
            get_bundle_file_name(STYLE_HASH_NAME, 'defaultpackage_configs.bundle', 'ab' * 16),
            '{0}.bundle'.format('ab' * 16))

    def test_bundle_name(self):
        self.assertEqual(
            get_bundle_file_name(STYLE_BUNDLE_NAME, 'defaultpackage_configs.bundle', 'ab' * 16),
            'defaultpackage_configs.bundle')

    def test_bundle_name_hash_name(self):
        self.assertEqual(
            get_bundle_file_name(
                STYLE_BUNDLE_NAME_HASH_NAME, 'defaultpackage_configs.bundle', 'cd' * 16),
            'defaultpackage_configs_{0}.bundle'.format('cd' * 16))

    def test_bundle_name_hash_name_without_extension(self):
        self.assertEqual(
            get_bundle_file_name(STYLE_BUNDLE_NAME_HASH_NAME, 'rawfile', 'ee' * 16),
            'rawfile_{0}'.format('ee' * 16))


class ManifestRoundtripTests(unittest.TestCase):
    def test_roundtrip_hash_name(self):
        original = _build_manifest(STYLE_HASH_NAME, include_guid=True, addressable=True)
        parsed = parse_manifest(serialize_manifest(original))
        self.assertEqual(parsed.package_name, original.package_name)
        self.assertEqual(parsed.package_version, original.package_version)
        self.assertEqual(parsed.style_name, 'HashName')
        self.assertEqual(len(parsed.assets), 2)
        self.assertEqual(len(parsed.bundles), 3)
        self.assertEqual(parsed.assets[0].asset_path, 'Assets/GameMain/Configs/ABTest.json')
        self.assertEqual(parsed.assets[0].address, 'cfg')
        self.assertEqual(parsed.bundles[0].file_name, original.bundles[0].file_name)
        self.assertEqual(parsed.bundles[2].file_name, original.bundles[2].file_name)
        self.assertEqual(parsed.bundles[0].tags, ('builtin',))

    def test_roundtrip_bundle_name_hash_name(self):
        original = _build_manifest(STYLE_BUNDLE_NAME_HASH_NAME)
        parsed = parse_manifest(serialize_manifest(original))
        self.assertEqual(parsed.style_name, 'BundleName_HashName')
        self.assertTrue(parsed.bundles[0].file_name.startswith('defaultpackage_configs_'))
        self.assertTrue(parsed.bundles[0].file_name.endswith('.bundle'))

    def test_rejects_bad_magic(self):
        data = serialize_manifest(_build_manifest())
        data = b'\x00' + data[1:]
        with self.assertRaises(ManifestError):
            parse_manifest(data)

    def test_rejects_bad_version(self):
        data = bytearray(serialize_manifest(_build_manifest()))
        struct_version = FILE_MAGIC.to_bytes(4, 'little')
        self.assertEqual(bytes(data[:4]), struct_version)
        data[4:8] = (99).to_bytes(4, 'little')
        with self.assertRaises(ManifestError):
            parse_manifest(bytes(data))


class UnpackAndDiffTests(unittest.TestCase):
    def test_unpack_renames_hash_files(self):
        manifest = _build_manifest(STYLE_HASH_NAME)
        with tempfile.TemporaryDirectory() as temp:
            aab = os.path.join(temp, 'app.aab')
            out_dir = os.path.join(temp, 'out')
            _write_fake_aab(aab, manifest)
            result = yooasset_unpack.unpack_package(aab, out_dir)
            configs = os.path.join(out_dir, 'defaultpackage_configs.bundle')
            raw = os.path.join(out_dir, 'rawfile')
            self.assertTrue(os.path.isfile(configs))
            self.assertTrue(os.path.isfile(raw))
            with open(configs, 'rb') as handle:
                self.assertEqual(handle.read(), b'body-defaultpackage_configs.bundle')
            self.assertFalse(os.path.isfile(os.path.join(out_dir, manifest.bundles[0].file_name)))
            self.assertIn('BuiltinCatalog.json', result['unmapped'])
            self.assertTrue(os.path.isfile(os.path.join(out_dir, 'mapping.json')))
            self.assertTrue(os.path.isfile(os.path.join(out_dir, 'bundles.csv')))
            self.assertTrue(os.path.isfile(os.path.join(out_dir, 'assets.csv')))

    def test_unpack_accepts_quoted_windows_path(self):
        manifest = _build_manifest(STYLE_HASH_NAME)
        with tempfile.TemporaryDirectory() as temp:
            aab = os.path.join(temp, 'app.aab')
            out_dir = os.path.join(temp, 'out')
            _write_fake_aab(aab, manifest)
            yooasset_unpack.unpack_package('"{0}"'.format(aab), out_dir)
            self.assertTrue(os.path.isfile(os.path.join(out_dir, 'defaultpackage_configs.bundle')))

    def test_unpack_builtin_only_skips_update(self):
        manifest = _build_manifest(STYLE_HASH_NAME)
        with tempfile.TemporaryDirectory() as temp:
            aab = os.path.join(temp, 'app.aab')
            out_dir = os.path.join(temp, 'out')
            _write_fake_aab(aab, manifest)
            yooasset_unpack.unpack_package(aab, out_dir, builtin_only=True)
            self.assertTrue(os.path.isfile(os.path.join(out_dir, 'defaultpackage_configs.bundle')))
            self.assertFalse(os.path.isfile(os.path.join(out_dir, 'defaultpackage_update_map.bundle')))
            self.assertTrue(os.path.isfile(os.path.join(out_dir, manifest.bundles[1].file_name)))

    def test_diff_by_bundle_name_across_styles(self):
        old = _build_manifest(STYLE_HASH_NAME)
        new = _build_manifest(STYLE_BUNDLE_NAME_HASH_NAME)
        new.bundles[0].file_size = 140
        new.bundles[0].file_hash = _hash(111)
        new.bundles[0].file_name = get_bundle_file_name(
            STYLE_BUNDLE_NAME_HASH_NAME, new.bundles[0].bundle_name, new.bundles[0].file_hash)
        rows, summary = yooasset_unpack.diff_manifests(old, new)
        changed = [row for row in rows if row['Change'] == 'changed']
        self.assertEqual(summary['changed'], 1)
        self.assertEqual(changed[0]['BundleName'], 'defaultpackage_configs.bundle')
        self.assertEqual(changed[0]['DeltaSize'], 40)

    def test_cli_dump_and_diff(self):
        old = _build_manifest(STYLE_HASH_NAME)
        new = _build_manifest(STYLE_BUNDLE_NAME_HASH_NAME)
        new.package_version = '2026-02-02-02-02-02'
        new.bundles.append(_bundle('defaultpackage_added.bundle', 44, 9, ('builtin',), STYLE_BUNDLE_NAME_HASH_NAME))
        with tempfile.TemporaryDirectory() as temp:
            old_aab = os.path.join(temp, 'old.aab')
            new_aab = os.path.join(temp, 'new.aab')
            dump_dir = os.path.join(temp, 'dump')
            diff_csv = os.path.join(temp, 'diff.csv')
            _write_fake_aab(old_aab, old)
            _write_fake_aab(new_aab, new)
            self.assertEqual(yooasset_unpack.main(['dump', old_aab, '-o', dump_dir]), 0)
            self.assertEqual(yooasset_unpack.main(['diff', old_aab, new_aab, '-o', diff_csv]), 0)
            with open(os.path.join(dump_dir, 'bundles.csv'), encoding='utf-8-sig') as handle:
                text = handle.read()
            self.assertIn('defaultpackage_configs.bundle', text)
            with open(diff_csv, encoding='utf-8-sig') as handle:
                diff_text = handle.read()
            self.assertIn('defaultpackage_added.bundle', diff_text)


@unittest.skipUnless(os.path.isfile(WINDOWS_BYTES) and os.path.isfile(WINDOWS_REPORT),
                     'Windows YooAsset artifacts are not present')
class WindowsArtifactTests(unittest.TestCase):
    def test_bytes_matches_report(self):
        with open(WINDOWS_BYTES, 'rb') as handle:
            manifest = parse_manifest(handle.read())
        with open(WINDOWS_REPORT, encoding='utf-8') as handle:
            report = json.load(handle)
        report_map = {item['BundleName']: item for item in report['BundleInfos']}
        self.assertEqual(manifest.style_name, 'HashName')
        self.assertEqual(len(manifest.bundles), len(report['BundleInfos']))
        for bundle in manifest.bundles:
            item = report_map[bundle.bundle_name]
            self.assertEqual(item['FileName'], bundle.file_name)
            self.assertEqual(item['FileHash'], bundle.file_hash)
            self.assertEqual(item['FileSize'], bundle.file_size)

    def test_open_artifacts_directory(self):
        with open_package_source(WINDOWS_ARTIFACTS) as source:
            manifest = source.load_manifest()
        self.assertEqual(manifest.package_name, 'DefaultPackage')
        self.assertGreater(len(manifest.bundles), 0)
        self.assertTrue(source.exists(manifest.bundles[0].file_name))


@unittest.skipUnless(os.path.isfile(AAB_QA) and os.path.isfile(AAB_DEV),
                     'Android size-compare AABs are not present')
class AndroidAabTests(unittest.TestCase):
    def test_restore_same_bundle_name_across_file_name_styles(self):
        with open_package_source(AAB_QA) as qa_source:
            qa = qa_source.load_manifest()
            qa_present = set(qa_source.list_files())
        with open_package_source(AAB_DEV) as dev_source:
            dev = dev_source.load_manifest()
            dev_present = set(dev_source.list_files())
        self.assertEqual(qa.style_name, 'HashName')
        self.assertEqual(dev.style_name, 'BundleName_HashName')
        self.assertEqual(qa.bundle_by_name()['defaultpackage_configs.bundle'].file_hash,
                         'd377ef566f244dc7acaf81480ade8d2f')
        self.assertIn(qa.bundle_by_name()['defaultpackage_configs.bundle'].file_name, qa_present)
        self.assertIn(dev.bundle_by_name()['defaultpackage_configs.bundle'].file_name, dev_present)
        self.assertEqual(
            qa.bundle_by_name()['defaultpackage_configs.bundle'].file_name,
            'd377ef566f244dc7acaf81480ade8d2f.bundle')
        self.assertEqual(
            dev.bundle_by_name()['defaultpackage_configs.bundle'].file_name,
            'defaultpackage_configs_d377ef566f244dc7acaf81480ade8d2f.bundle')

    @unittest.skipUnless(os.path.isfile(AAB_PRO), 'pro AAB is not present')
    def test_pro_aab_is_hash_name(self):
        with open_package_source(AAB_PRO) as source:
            manifest = source.load_manifest()
        self.assertEqual(manifest.style_name, 'HashName')
        self.assertIn('defaultpackage_configs.bundle', manifest.bundle_by_name())


if __name__ == '__main__':
    unittest.main()
