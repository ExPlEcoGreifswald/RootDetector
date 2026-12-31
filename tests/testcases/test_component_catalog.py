"""Installer build tests: synthetic archives only; no network, Torch or PyInstaller."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import component_catalog as catalog
from runtime_manifest import required_dlls, sha256_file, validate_runtime, write_runtime_manifest
from windows_components import MODEL_ROOT, WHEEL_SHA256, validate_catalog


VERSION = '0.1.0-rc.10'


class BuildTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.models = self.root / 'models'
        self.wheels = self.root / 'wheels'
        self.wheels.mkdir()
        self.payload = self.root / 'installer-payload'
        self.libs = self.payload / catalog.LIBRARY_DIR
        self.libs.mkdir(parents=True)
        self.manifest = {}
        for name in ('detection/WM', 'detection/beech', 'exclusion_mask/WMmask',
                     'exclusion_mask/beechmask', 'tracking/match'):
            relative = name + '.pt.zip'
            path = self.models / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
            self.manifest[relative] = {'sha256': sha256_file(path), 'url': MODEL_ROOT + 'models-v1/' + path.name}
        self.pins = patch.dict(WHEEL_SHA256)
        self.pins.start()
        self.addCleanup(self.pins.stop)
        for variant in catalog.VARIANTS:
            path = catalog.wheel_path(self.wheels, variant)
            with zipfile.ZipFile(str(path), 'w') as archive:
                archive.writestr('torch/lib/', b'')
                archive.writestr('torch/license', b'license')
                for name in required_dlls(variant) | {'extra.dll', 'extra.LIB', 'notice.txt'}:
                    archive.writestr('torch/lib/' + name, name.encode())
                    if variant == 'cu113':
                        (self.libs / name).write_bytes(name.encode())
            WHEEL_SHA256[variant] = sha256_file(path)

    def make_catalog(self):
        return catalog.make_catalog(VERSION, self.wheels, self.models, self.manifest)

    def test_build_and_setup_agree_on_exact_runtime_and_models(self):
        (self.models / 'tracking/personal.pt.zip').write_bytes(b'local custom model')
        output = self.root / 'components.json'
        catalog.write_json(output, self.make_catalog())
        data = json.loads(output.read_text())
        validate_catalog(data)
        self.assertEqual(data['app_version'], VERSION)
        self.assertEqual(set(data['models']), set(self.manifest))
        for path, model in data['models'].items():
            self.assertEqual(model['size'], (self.models / path).stat().st_size)
        for variant, wheel in data['runtimes'].items():
            self.assertEqual(set(wheel['files']), required_dlls(variant) | {'extra.dll', 'notice.txt'})
            self.assertEqual(wheel['files']['extra.dll'], {
                'sha256': hashlib.sha256(b'extra.dll').hexdigest(), 'size': len(b'extra.dll'),
            })
            self.assertEqual(wheel['size'], catalog.wheel_path(self.wheels, variant).stat().st_size)

    def test_cache_uses_only_verified_wheels_and_preserves_old_file_on_failed_fetch(self):
        wheel = catalog.wheel_path(self.wheels, 'cpu')
        expected = wheel.read_bytes()
        with patch.object(catalog, 'download_wheel') as fetch:
            catalog.fetch_wheels(self.wheels)
            fetch.assert_not_called()
            wheel.write_bytes(b'previous')
            fetch.side_effect = lambda variant, path: path.write_bytes(b'bad download')
            with self.assertRaisesRegex(RuntimeError, 'checksum mismatch'):
                catalog.fetch_wheels(self.wheels)
            self.assertEqual(wheel.read_bytes(), b'previous')
            fetch.side_effect = lambda variant, path: path.write_bytes(expected)
            catalog.fetch_wheels(self.wheels)
            self.assertEqual(wheel.read_bytes(), expected)

    def test_rejects_damaged_wheel_before_indexing(self):
        catalog.wheel_path(self.wheels, 'cu113').write_bytes(b'corrupt')
        with self.assertRaisesRegex(RuntimeError, 'damaged'):
            self.make_catalog()

    def test_rejects_unsafe_wheel_names_even_if_pinned(self):
        wheel = catalog.wheel_path(self.wheels, 'cpu')
        with zipfile.ZipFile(str(wheel), 'a') as archive:
            archive.writestr('torch/lib/../outside.dll', b'x')
        WHEEL_SHA256['cpu'] = sha256_file(wheel)
        with self.assertRaisesRegex(RuntimeError, 'Invalid filename'):
            self.make_catalog()

    def test_rejects_missing_or_damaged_model_and_unexpected_release_url(self):
        path = 'tracking/match.pt.zip'
        self.manifest[path]['url'] = 'https://example.invalid/match.pt.zip'
        with self.assertRaisesRegex(RuntimeError, 'release URL'):
            self.make_catalog()
        (self.models / path).write_bytes(b'damaged')
        with self.assertRaisesRegex(ValueError, 'changed release model'):
            self.make_catalog()
        del self.manifest[path]
        with self.assertRaisesRegex(ValueError, 'five'):
            self.make_catalog()

    def test_offline_trim_preserves_every_dll_and_notice_and_records_savings(self):
        excluded = catalog.trim_build_libraries(self.payload)
        self.assertEqual(excluded, {'extra.LIB': len(b'extra.LIB')})
        self.assertTrue((self.libs / 'notice.txt').exists())
        write_runtime_manifest(self.libs, 'cu113')
        manifest = validate_runtime(self.libs, 'cu113')
        data = self.make_catalog()
        catalog.check_runtime_files(manifest, data)
        catalog.measure_payload(self.payload, excluded)
        size = json.loads((self.root / 'installer-sizes.json').read_text())
        self.assertEqual(size['excluded_bytes'], len(b'extra.LIB'))
        self.assertEqual(size['excluded_files'], excluded)
        self.assertEqual(size['runtime_bytes'], sum(path.stat().st_size for path in self.libs.iterdir()))
        del manifest['files']['extra.dll']
        with self.assertRaisesRegex(ValueError, 'extra.dll'):
            catalog.check_runtime_files(manifest, data)
        with self.assertRaisesRegex(ValueError, 'fresh staging'):
            catalog.trim_build_libraries(self.payload, online=True)
        validate_runtime(self.libs, 'cu113')

    def test_online_payload_contains_no_runtime_or_private_weights(self):
        helper = self.root / 'helper'
        helper.mkdir()
        (helper / 'RootDetectorComponents.exe').write_bytes(b'helper')
        (self.payload / 'models').mkdir()
        for name in ('RootDetector.exe', 'main/main.exe', 'models/pretrained_models.txt'):
            (self.payload / name).write_text('app')
        excluded = catalog.trim_build_libraries(self.payload, online=True)
        self.assertIn('torch_cuda.dll', excluded)
        self.assertFalse(self.libs.exists())
        for name in ('INSTALL-MODE.txt', 'ONLINE-MODE.txt'):
            (self.payload / name).write_text('installed')
        catalog.check_online_payload(self.payload, helper)
        for path in ('StartRootDetector.bat', 'models/researcher.pt.zip', 'main/accidental.pt.zip'):
            (self.payload / path).write_bytes(b'leak')
            with self.assertRaisesRegex(ValueError, 'must not bundle'):
                catalog.check_online_payload(self.payload, helper)
            (self.payload / path).unlink()
        shadow = self.payload / 'main/torch_cpu.dll'
        shadow.write_bytes(b'wrong DLL')
        with self.assertRaisesRegex(ValueError, 'duplicate PyTorch DLL'):
            catalog.check_online_payload(self.payload, helper)
        shadow.unlink()
        (helper / 'torch').mkdir()
        with self.assertRaisesRegex(ValueError, 'Unexpected dependencies'):
            catalog.check_online_payload(self.payload, helper)

    def test_assembly_keeps_cpu_and_cuda_notices_and_updates_size_report(self):
        online = self.root / 'online-payload'
        for payload, variant in ((online, 'cpu'), (self.payload, 'cu113')):
            notices = payload / 'licenses'
            notices.mkdir(parents=True)
            (notices / ('torch-1.10.1+' + variant + '-1-LICENSE')).write_bytes(variant.encode())
        (self.payload / 'licenses/ignored.txt').write_bytes(b'other package')
        catalog.measure_payload(online, {}, online=True)
        catalog.include_cuda_notices(online, self.payload)
        self.assertEqual(sorted(n.read_bytes() for n in (online / 'licenses').iterdir()), [b'cpu', b'cu113'])
        self.assertEqual(json.loads(catalog.size_report(online).read_text())['payload_bytes'], 8)

    def test_pair_rejects_leftovers_from_another_ci_run(self):
        online = self.root / 'online-payload'
        info = 'Version: test\nRepository: fork\nCommit: abcdef\nGitHub Actions run: 11\n'
        for payload in (self.payload, online):
            (payload / 'models').mkdir(parents=True)
            (payload / 'models/pretrained_models.txt').write_text('models')
            (payload / 'release.json').write_text('{}')
            (payload / 'BUILD-INFO.txt').write_text(info)
        catalog.check_pair(online, self.payload)
        (online / 'BUILD-INFO.txt').write_text(info.replace('11', '10'))
        with self.assertRaisesRegex(ValueError, 'provenance'):
            catalog.check_pair(online, self.payload)
