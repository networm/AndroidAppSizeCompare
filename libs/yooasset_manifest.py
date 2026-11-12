#!/usr/bin/env python
# -*- coding: UTF-8 -*-
"""Parse YooAsset PackageManifest v2 binary and map HashName back to BundleName."""

from __future__ import print_function

import os
import struct
import zipfile
from collections import OrderedDict

FILE_MAGIC = 0x594F4F
FILE_VERSION = 2
MIN_FILE_SIZE = 41
MAX_FILE_SIZE = 104857600

STYLE_HASH_NAME = 0
STYLE_BUNDLE_NAME = 1
STYLE_BUNDLE_NAME_HASH_NAME = 2
STYLE_NAMES = {
    STYLE_HASH_NAME: 'HashName',
    STYLE_BUNDLE_NAME: 'BundleName',
    STYLE_BUNDLE_NAME_HASH_NAME: 'BundleName_HashName',
}

YOO_FOLDER_NAME = 'yoo'
VERSION_SUFFIX = '.version'
BYTES_SUFFIX = '.bytes'
BUILTIN_CATALOG_NAMES = ('BuiltinCatalog.bytes', 'BuiltinCatalog.json')


class ManifestError(ValueError):
    """YooAsset manifest is missing, encrypted, or not version 2."""


class PackageAsset(object):
    def __init__(self, address, asset_path, asset_guid, bundle_id, dependent_bundle_ids, tags):
        self.address = address
        self.asset_path = asset_path
        self.asset_guid = asset_guid
        self.bundle_id = bundle_id
        self.dependent_bundle_ids = tuple(dependent_bundle_ids)
        self.tags = tuple(tags)


class PackageBundle(object):
    def __init__(self, bundle_name, unity_crc, file_hash, file_crc, file_size, encrypted,
                 tags, dependent_bundle_ids, file_name):
        self.bundle_name = bundle_name
        self.unity_crc = unity_crc
        self.file_hash = file_hash
        self.file_crc = file_crc
        self.file_size = file_size
        self.encrypted = encrypted
        self.tags = tuple(tags)
        self.dependent_bundle_ids = tuple(dependent_bundle_ids)
        self.file_name = file_name

    def has_tag(self, tag):
        if not tag:
            return False
        return tag in self.tags

    def has_any_tag(self, tags):
        if not tags:
            return False
        tag_set = set(tags)
        return any(item in tag_set for item in self.tags)


class PackageManifest(object):
    def __init__(self):
        self.file_version = FILE_VERSION
        self.enable_addressable = False
        self.support_extensionless = False
        self.location_to_lower = False
        self.include_asset_guid = False
        self.replace_asset_path_with_address = False
        self.output_name_style = STYLE_HASH_NAME
        self.build_bundle_type = 0
        self.build_pipeline = ''
        self.package_name = ''
        self.package_version = ''
        self.package_note = ''
        self.assets = []
        self.bundles = []

    @property
    def style_name(self):
        return STYLE_NAMES.get(self.output_name_style, str(self.output_name_style))

    def bundle_by_name(self):
        return OrderedDict((bundle.bundle_name, bundle) for bundle in self.bundles)

    def bundle_by_file_name(self):
        return OrderedDict((bundle.file_name, bundle) for bundle in self.bundles)

    def filter_bundles(self, builtin_only=False, builtin_tag='builtin'):
        if not builtin_only:
            return list(self.bundles)
        return [bundle for bundle in self.bundles if bundle.has_tag(builtin_tag)]


class _Reader(object):
    def __init__(self, data):
        self._data = data
        self._pos = 0

    @property
    def leftover(self):
        return len(self._data) - self._pos

    def _need(self, count):
        if count < 0 or self._pos + count > len(self._data):
            raise ManifestError(
                'Manifest truncated at offset {0}/{1}, need {2} bytes.'.format(
                    self._pos, len(self._data), count))

    def u8(self):
        self._need(1)
        value = self._data[self._pos]
        self._pos += 1
        return value

    def boolean(self):
        return self.u8() == 1

    def u16(self):
        self._need(2)
        value = struct.unpack_from('<H', self._data, self._pos)[0]
        self._pos += 2
        return value

    def i32(self):
        self._need(4)
        value = struct.unpack_from('<i', self._data, self._pos)[0]
        self._pos += 4
        return value

    def u32(self):
        self._need(4)
        value = struct.unpack_from('<I', self._data, self._pos)[0]
        self._pos += 4
        return value

    def i64(self):
        self._need(8)
        value = struct.unpack_from('<q', self._data, self._pos)[0]
        self._pos += 8
        return value

    def string(self):
        count = self.u16()
        if count == 0:
            return ''
        self._need(count)
        value = self._data[self._pos:self._pos + count].decode('utf-8')
        self._pos += count
        return value

    def hash16(self):
        self._need(16)
        value = self._data[self._pos:self._pos + 16].hex()
        self._pos += 16
        return value

    def u16_array(self):
        count = self.u16()
        return [self.u16() for _ in range(count)]

    def i32_array(self):
        count = self.u16()
        return [self.i32() for _ in range(count)]

    def string_array(self):
        count = self.u16()
        return [self.string() for _ in range(count)]


class _Writer(object):
    def __init__(self):
        self._chunks = []

    def to_bytes(self):
        return b''.join(self._chunks)

    def u8(self, value):
        self._chunks.append(bytes((value & 0xFF,)))

    def boolean(self, value):
        self.u8(1 if value else 0)

    def u16(self, value):
        self._chunks.append(struct.pack('<H', value))

    def i32(self, value):
        self._chunks.append(struct.pack('<i', value))

    def u32(self, value):
        self._chunks.append(struct.pack('<I', value))

    def i64(self, value):
        self._chunks.append(struct.pack('<q', value))

    def string(self, value):
        if not value:
            self.u16(0)
            return
        encoded = value.encode('utf-8')
        if len(encoded) > 0xFFFF:
            raise ManifestError('String exceeds uint16 length.')
        self.u16(len(encoded))
        self._chunks.append(encoded)

    def hash16(self, value):
        if value is None or len(value) != 32:
            raise ManifestError('Hash string length must be 32, got: {0!r}.'.format(value))
        self._chunks.append(bytes.fromhex(value))

    def u16_array(self, values):
        values = list(values or ())
        if len(values) > 0xFFFF:
            raise ManifestError('Array exceeds uint16 length.')
        self.u16(len(values))
        for item in values:
            self.u16(item)

    def i32_array(self, values):
        values = list(values or ())
        if len(values) > 0xFFFF:
            raise ManifestError('Array exceeds uint16 length.')
        self.u16(len(values))
        for item in values:
            self.i32(item)

    def string_array(self, values):
        values = list(values or ())
        if len(values) > 0xFFFF:
            raise ManifestError('Array exceeds uint16 length.')
        self.u16(len(values))
        for item in values:
            self.string(item)


def get_bundle_file_name(name_style, bundle_name, file_hash):
    """Match YooAsset BundleFileNaming.GetBundleFileName."""
    if name_style == STYLE_HASH_NAME:
        extension = os.path.splitext(bundle_name)[1]
        return '{0}{1}'.format(file_hash, extension)
    if name_style == STYLE_BUNDLE_NAME:
        return bundle_name
    if name_style == STYLE_BUNDLE_NAME_HASH_NAME:
        extension = os.path.splitext(bundle_name)[1]
        if not extension:
            return '{0}_{1}'.format(bundle_name, file_hash)
        stem = bundle_name[:bundle_name.rfind('.')]
        return '{0}_{1}{2}'.format(stem, file_hash, extension)
    raise ManifestError('Invalid name style: {0}.'.format(name_style))


def _resolve_tags(tag_table, indices):
    tags = []
    for index in indices:
        if index >= len(tag_table):
            raise ManifestError('Invalid tag index: {0}.'.format(index))
        tags.append(tag_table[index])
    return tags


def _resolve_path(directory_table, dir_index, file_name):
    if dir_index >= len(directory_table):
        raise ManifestError('Invalid directory index: {0}.'.format(dir_index))
    directory = directory_table[dir_index]
    if not directory:
        return file_name
    return directory + '/' + file_name


def parse_manifest(data):
    """Deserialize an unencrypted YooAsset PackageManifest v2 buffer."""
    if data is None or len(data) < MIN_FILE_SIZE:
        raise ManifestError('Manifest is empty or smaller than {0} bytes.'.format(MIN_FILE_SIZE))
    if len(data) > MAX_FILE_SIZE:
        raise ManifestError('Manifest exceeds {0} bytes.'.format(MAX_FILE_SIZE))

    reader = _Reader(data)
    magic = reader.u32()
    if magic != FILE_MAGIC:
        raise ManifestError(
            'Manifest file format is invalid or encrypted (magic={0:#x}, expected {1:#x}).'.format(
                magic, FILE_MAGIC))

    file_version = reader.i32()
    if file_version != FILE_VERSION:
        raise ManifestError(
            'Manifest file version is not compatible: {0} != {1}.'.format(
                file_version, FILE_VERSION))

    manifest = PackageManifest()
    manifest.file_version = file_version
    manifest.enable_addressable = reader.boolean()
    manifest.support_extensionless = reader.boolean()
    manifest.location_to_lower = reader.boolean()
    manifest.include_asset_guid = reader.boolean()
    manifest.replace_asset_path_with_address = reader.boolean()
    manifest.output_name_style = reader.i32()
    manifest.build_bundle_type = reader.i32()
    manifest.build_pipeline = reader.string()
    manifest.package_name = reader.string()
    manifest.package_version = reader.string()
    manifest.package_note = reader.string()

    tag_table = reader.string_array()
    directory_table = reader.string_array()

    asset_count = reader.i32()
    assets = []
    for _ in range(asset_count):
        address = reader.string() if manifest.enable_addressable else ''
        dir_index = reader.u16()
        file_name = reader.string()
        asset_path = _resolve_path(directory_table, dir_index, file_name)
        asset_guid = reader.hash16() if manifest.include_asset_guid else ''
        tags = _resolve_tags(tag_table, reader.u16_array())
        bundle_id = reader.i32()
        dependent_bundle_ids = reader.i32_array()
        assets.append(PackageAsset(
            address, asset_path, asset_guid, bundle_id, dependent_bundle_ids, tags))

    bundle_count = reader.i32()
    bundles = []
    for _ in range(bundle_count):
        bundle_name = reader.string()
        unity_crc = reader.u32()
        file_hash = reader.hash16()
        file_crc = reader.u32()
        file_size = reader.i64()
        encrypted = reader.boolean()
        tags = _resolve_tags(tag_table, reader.u16_array())
        dependent_bundle_ids = reader.i32_array()
        file_name = get_bundle_file_name(manifest.output_name_style, bundle_name, file_hash)
        bundles.append(PackageBundle(
            bundle_name, unity_crc, file_hash, file_crc, file_size, encrypted,
            tags, dependent_bundle_ids, file_name))

    if reader.leftover != 0:
        raise ManifestError('Manifest has {0} leftover bytes after parse.'.format(reader.leftover))

    manifest.assets = assets
    manifest.bundles = bundles
    return manifest


def _split_asset_path(asset_path):
    slash = asset_path.rfind('/')
    if slash < 0:
        return '', asset_path
    return asset_path[:slash], asset_path[slash + 1:]


def _build_lookup_table(values):
    table = []
    index_of = {}
    for value in values:
        if value in index_of:
            continue
        index_of[value] = len(table)
        table.append(value)
    return table, index_of


def serialize_manifest(manifest):
    """Serialize an unencrypted YooAsset PackageManifest v2 buffer (for tests)."""
    directories = []
    tags = []
    for asset in manifest.assets:
        directory, _file_name = _split_asset_path(asset.asset_path)
        directories.append(directory)
        tags.extend(asset.tags)
    for bundle in manifest.bundles:
        tags.extend(bundle.tags)

    directory_table, directory_index = _build_lookup_table(directories)
    tag_table, tag_index = _build_lookup_table(tags)

    writer = _Writer()
    writer.u32(FILE_MAGIC)
    writer.i32(FILE_VERSION)
    writer.boolean(manifest.enable_addressable)
    writer.boolean(manifest.support_extensionless)
    writer.boolean(manifest.location_to_lower)
    writer.boolean(manifest.include_asset_guid)
    writer.boolean(manifest.replace_asset_path_with_address)
    writer.i32(manifest.output_name_style)
    writer.i32(manifest.build_bundle_type)
    writer.string(manifest.build_pipeline)
    writer.string(manifest.package_name)
    writer.string(manifest.package_version)
    writer.string(manifest.package_note)
    writer.string_array(tag_table)
    writer.string_array(directory_table)

    writer.i32(len(manifest.assets))
    for asset in manifest.assets:
        if manifest.enable_addressable:
            writer.string(asset.address)
        directory, file_name = _split_asset_path(asset.asset_path)
        if directory not in directory_index:
            raise ManifestError('Directory not in table: {0}'.format(directory))
        writer.u16(directory_index[directory])
        writer.string(file_name)
        if manifest.include_asset_guid:
            writer.hash16(asset.asset_guid)
        writer.u16_array([tag_index[tag] for tag in asset.tags])
        writer.i32(asset.bundle_id)
        writer.i32_array(asset.dependent_bundle_ids)

    writer.i32(len(manifest.bundles))
    for bundle in manifest.bundles:
        writer.string(bundle.bundle_name)
        writer.u32(bundle.unity_crc)
        writer.hash16(bundle.file_hash)
        writer.u32(bundle.file_crc)
        writer.i64(bundle.file_size)
        writer.boolean(bundle.encrypted)
        writer.u16_array([tag_index[tag] for tag in bundle.tags])
        writer.i32_array(bundle.dependent_bundle_ids)
    return writer.to_bytes()


def normalize_user_path(path):
    """Strip whitespace and wrapping quotes from Windows 'Copy as path'."""
    text = (path or '').strip()
    while len(text) >= 2 and text[0] == text[-1] and text[0] in '"\'':
        text = text[1:-1].strip()
    return text


def normalize_zip_path(path):
    return (path or '').replace('\\', '/').lstrip('/')


def decode_zip_filename(filename, flag_bits=0):
    """Decode zip entry names. AABs often store UTF-8 without the UTF-8 flag."""
    if not filename:
        return filename
    if flag_bits & 0x800:
        return filename
    try:
        raw = filename.encode('cp437')
    except UnicodeEncodeError:
        return filename
    for encoding in ('utf-8', 'gb18030'):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return filename


def _posix_dir(path):
    path = normalize_zip_path(path)
    slash = path.rfind('/')
    if slash < 0:
        return ''
    return path[:slash]


def _posix_join(directory, name):
    directory = normalize_zip_path(directory)
    name = normalize_zip_path(name)
    if not directory:
        return name
    return directory + '/' + name


def _package_name_from_version_file(filename):
    stem = os.path.splitext(os.path.basename(filename))[0]
    return stem


def _manifest_file_name(package_name, package_version):
    return '{0}_{1}{2}'.format(package_name, package_version, BYTES_SUFFIX)


class PackageSource(object):
    """Read a YooAsset package directory from a zip archive or a folder."""

    def __init__(self, kind, root, package_dir, archive_path=None):
        self.kind = kind
        self.root = root
        self.package_dir = package_dir
        self.archive_path = archive_path
        self.package_name = ''
        self.package_version = ''
        self.version_file = ''
        self.manifest_file = ''
        self._zip = None
        self._zip_map = None

    def close(self):
        if self._zip is not None:
            self._zip.close()
            self._zip = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close()

    def _ensure_zip(self):
        if self._zip is None:
            self._zip = zipfile.ZipFile(self.root, 'r')
            self._zip_map = {}
            for info in self._zip.infolist():
                original = info.filename
                decoded = normalize_zip_path(decode_zip_filename(original, info.flag_bits))
                self._zip_map[decoded] = original
                original_norm = normalize_zip_path(original)
                if original_norm not in self._zip_map:
                    self._zip_map[original_norm] = original
        return self._zip

    def _full_name(self, name):
        return _posix_join(self.package_dir, name)

    def _zip_entry(self, name):
        path = self._full_name(name)
        entry = self._zip_map.get(path) if self._zip_map is not None else None
        if entry is None:
            raise KeyError(path)
        return entry

    def list_files(self):
        if self.kind == 'zip':
            self._ensure_zip()
            prefix = self.package_dir
            if prefix:
                prefix = prefix.rstrip('/') + '/'
            names = []
            for path in self._zip_map:
                if path.endswith('/'):
                    continue
                if prefix:
                    if not path.startswith(prefix):
                        continue
                    relative = path[len(prefix):]
                else:
                    relative = path
                if relative and '/' not in relative:
                    names.append(relative)
            return names

        names = []
        if not self.package_dir or not os.path.isdir(self.package_dir):
            return names
        for filename in os.listdir(self.package_dir):
            full = os.path.join(self.package_dir, filename)
            if os.path.isfile(full):
                names.append(filename)
        return names

    def exists(self, name):
        if self.kind == 'zip':
            self._ensure_zip()
            return self._full_name(name) in self._zip_map
        return os.path.isfile(os.path.join(self.package_dir, name))

    def read(self, name):
        if self.kind == 'zip':
            self._ensure_zip()
            return self._ensure_zip().read(self._zip_entry(name))
        path = os.path.join(self.package_dir, name)
        with open(path, 'rb') as handle:
            return handle.read()

    def copy_file(self, name, dest_path):
        directory = os.path.dirname(dest_path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        if self.kind == 'zip':
            self._ensure_zip()
            with self._ensure_zip().open(self._zip_entry(name)) as source:
                with open(dest_path, 'wb') as dest:
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        dest.write(chunk)
            return
        import shutil
        shutil.copy2(os.path.join(self.package_dir, name), dest_path)

    def load_manifest(self):
        if not self.manifest_file:
            raise ManifestError('Package manifest file was not resolved.')
        return parse_manifest(self.read(self.manifest_file))


def _iter_version_entries_in_zip(zip_file):
    for item in zip_file.namelist():
        path = normalize_zip_path(item)
        if path.endswith('/') or not path.endswith(VERSION_SUFFIX):
            continue
        yield path


def _iter_version_files_in_dir(root):
    for dirpath, _dirnames, filenames in os.walk(root):
        for filename in filenames:
            if filename.endswith(VERSION_SUFFIX):
                yield os.path.join(dirpath, filename)


def _read_text(source, name):
    data = source.read(name)
    return data.decode('utf-8').strip()


def _resolve_manifest_file(source, package_name, package_version):
    preferred = _manifest_file_name(package_name, package_version)
    if source.exists(preferred):
        return preferred
    suffix = '_{0}{1}'.format(package_version, BYTES_SUFFIX)
    matches = [name for name in source.list_files()
               if name.endswith(suffix) and name not in BUILTIN_CATALOG_NAMES]
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise ManifestError(
            'Multiple manifest files for version {0}: {1}.'.format(package_version, matches))
    raise ManifestError(
        'Package manifest not found: {0} (package={1}, version={2}).'.format(
            preferred, package_name, package_version))


def _score_version_path(path):
    normalized = normalize_zip_path(path).lower()
    score = 0
    if '/{0}/'.format(YOO_FOLDER_NAME) in '/' + normalized:
        score += 10
    if os.path.basename(normalized).startswith('defaultpackage'):
        score += 1
    return score


def _bind_source_from_version(source, version_path):
    version_name = os.path.basename(version_path)
    source.package_dir = _posix_dir(version_path) if source.kind == 'zip' else os.path.dirname(version_path)
    source.version_file = version_name
    source.package_name = _package_name_from_version_file(version_name)
    source.package_version = _read_text(source, version_name)
    source.manifest_file = _resolve_manifest_file(source, source.package_name, source.package_version)
    return source


def _select_version_path(paths, package_name):
    if not paths:
        raise ManifestError('No YooAsset *.version file found.')
    if package_name:
        expected = package_name + VERSION_SUFFIX
        filtered = [path for path in paths if os.path.basename(path) == expected
                    or os.path.basename(path).endswith('_' + expected)]
        if not filtered:
            raise ManifestError(
                'Package {0} not found. Candidates: {1}.'.format(
                    package_name, [os.path.basename(path) for path in paths]))
        paths = filtered
    paths = sorted(paths, key=_score_version_path, reverse=True)
    return paths[0]


def open_package_source(path, package_name=''):
    """Open a YooAsset package from an AAB/APK/zip or a directory."""
    path = normalize_user_path(path)
    if not path:
        raise ManifestError('Source path is empty.')
    path = os.path.abspath(path)
    if not os.path.exists(path):
        raise ManifestError('Source not found: {0}'.format(path))

    if os.path.isdir(path):
        source = PackageSource('dir', path, path)
        version_files = list(_iter_version_files_in_dir(path))
        selected = _select_version_path(version_files, package_name)
        return _bind_source_from_version(source, selected)

    if not zipfile.is_zipfile(path):
        raise ManifestError('Source is not a zip/AAB/APK or directory: {0}'.format(path))

    source = PackageSource('zip', path, '', archive_path=path)
    zip_file = source._ensure_zip()
    version_files = list(_iter_version_entries_in_zip(zip_file))
    selected = _select_version_path(version_files, package_name)
    return _bind_source_from_version(source, selected)

