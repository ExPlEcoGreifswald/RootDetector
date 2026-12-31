"""Exercise the stand-alone installer helper without Windows, Torch or network."""
from hashlib import sha256
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

from runtime_manifest import MANIFEST_NAME, required_dlls, validate_runtime, write_runtime_manifest
import windows_components as components


def identity(data):
    return {'size': len(data), 'sha256': sha256(data).hexdigest()}


def wheel(variant):
    content = io.BytesIO()
    files = {}
    with zipfile.ZipFile(content, 'w') as archive:
        for name in sorted(required_dlls(variant)):
            data = (variant + name).encode()
            files[name] = identity(data)
            archive.writestr('torch/lib/' + name, data)
        archive.writestr('torch/lib/torch.lib', b'build-only library')
        archive.writestr('torch/other', b'not a library')
    return content.getvalue(), files


class TestWindowsComponents(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.manifest = self.root / 'components.json'
        self.installed = self.root / 'Root Detector'
        self.stage = self.root / 'stage'
        self.error = self.root / 'component-error.txt'
        self.args = ['prepare', '--manifest', str(self.manifest), '--installed', str(self.installed),
                     '--stage', str(self.stage), '--error-file', str(self.error)]
        self.catalog = {'schema': 1, 'app_version': '0.1.0-rc.10', 'platform': 'win_amd64',
                        'torch_version': '1.10.1', 'models_version': 'models-v1',
                        'runtimes': {}, 'models': {}}
        self.payloads = {}
        self.urls = []
        pins = {}
        for variant in ('cpu', 'cu113'):
            data, files = wheel(variant)
            url = components.WHEEL_URLS['torch==1.10.1+' + variant]
            self.payloads[url] = data
            self.catalog['runtimes'][variant] = dict(identity(data), url=url, files=files)
            pins[variant] = identity(data)['sha256']
        for kind, count in [('detection', 2), ('exclusion_mask', 2), ('tracking', 1)]:
            for index in range(count):
                name = '{}_{}.pt.zip'.format(kind, index)
                data = name.encode()
                url = components.MODEL_ROOT + 'models-v1/' + name
                self.payloads[url] = data
                self.catalog['models'][kind + '/' + name] = dict(identity(data), url=url)
        self.manifest.write_text(json.dumps(self.catalog))
        for mock in (patch.dict(components.WHEEL_SHA256, pins),
                     patch('urllib.request.urlopen', self.download),
                     patch.object(components, '_progress'),
                     patch.object(components, 'is_nvidia_gpu_present', return_value=False)):
            mock.start()
            self.addCleanup(mock.stop)

    def download(self, url, timeout):
        self.urls.append(url)
        return io.BytesIO(self.payloads[url])

    def previous(self, variant='cu113'):
        self.assertEqual(0, components.main(self.args + ['--variant', variant]))
        self.stage.rename(self.installed)
        (self.installed / 'INSTALL-MODE.txt').touch()
        (self.installed / 'RootDetector.exe').touch()
        if variant == 'cpu':
            (self.installed / 'ONLINE-MODE.txt').touch()
        (self.installed / 'release.json').write_text('{"version":"0.1.0-rc.9"}')
        manifest = self.installed / 'models/pretrained_models.txt'
        manifest.write_text(''.join('{}    : {} : {}\n'.format(name, data['url'], data['sha256'])
                                    for name, data in self.catalog['models'].items()))
        self.urls.clear()
        return self.installed / components.RUNTIME

    def test_auto_detect_and_complete_clean_install(self):
        detect = ['detect', '--installed', str(self.installed)]
        self.assertEqual(0, components.main(detect))
        components.is_nvidia_gpu_present.return_value = True
        self.assertEqual(10, components.main(detect))
        self.assertEqual(0, components.main(self.args))
        runtime = self.catalog['runtimes']['cu113']
        self.assertEqual('cu113', validate_runtime(self.stage / components.RUNTIME)['variant'])
        self.assertEqual([runtime['url']] + [m['url'] for m in self.catalog['models'].values()], self.urls)
        expected = {components.RUNTIME / name for name in list(runtime['files']) + [MANIFEST_NAME]}
        expected.update(Path('models') / name for name in self.catalog['models'])
        self.assertEqual(expected, {p.relative_to(self.stage) for p in self.stage.rglob('*') if p.is_file()})
        self.assertFalse(self.installed.exists())

    def test_reuse_verified_files_even_with_rc9_build_only_libraries(self):
        previous = self.previous()
        (previous / 'torch.lib').write_bytes(b'unneeded')
        write_runtime_manifest(previous, 'cu113')
        self.assertEqual(0, components.main(self.args))
        self.assertEqual('cu113', validate_runtime(self.stage / components.RUNTIME)['variant'])
        self.assertTrue((previous / 'torch.lib').exists())
        self.assertFalse((self.stage / components.RUNTIME / 'torch.lib').exists())
        self.assertEqual([], self.urls)

    def test_preserve_cpu_choice_and_repair_only_missing_and_damaged_models(self):
        self.previous('cpu')
        first, second = list(self.catalog['models'])[:2]
        (self.installed / 'models' / first).unlink()
        damaged = self.installed / 'models' / second
        damaged.write_bytes(b'X' * damaged.stat().st_size)
        components.is_nvidia_gpu_present.return_value = True
        self.assertEqual(0, components.main(self.args))
        self.assertEqual('cpu', validate_runtime(self.stage / components.RUNTIME)['variant'])
        self.assertEqual([self.catalog['models'][name]['url'] for name in [first, second]], self.urls)
        self.assertNotEqual(damaged.read_bytes(), (self.stage / 'models' / second).read_bytes())

    def test_explicit_cpu_selection_replaces_only_runtime(self):
        self.previous()
        self.assertEqual(0, components.main(self.args + ['--variant', 'cpu']))
        self.assertEqual('cpu', validate_runtime(self.stage / components.RUNTIME)['variant'])
        self.assertEqual([self.catalog['runtimes']['cpu']['url']], self.urls)

    def test_auto_does_not_downgrade_damaged_offline_install(self):
        previous = self.previous()
        (previous / 'torch_cuda.dll').unlink()
        (previous / MANIFEST_NAME).unlink()
        self.assertEqual(10, components.main(['detect', '--installed', str(self.installed)]))
        self.assertEqual(0, components.main(self.args))
        self.assertEqual('cu113', validate_runtime(self.stage / components.RUNTIME)['variant'])

    def test_repair_even_when_tampered_runtime_matches_its_local_manifest(self):
        previous = self.previous()
        dll = previous / 'torch_cpu.dll'
        dll.write_bytes(b'X' * dll.stat().st_size)
        write_runtime_manifest(previous, 'cu113')
        self.assertEqual(0, components.main(self.args))
        self.assertEqual([self.catalog['runtimes']['cu113']['url']], self.urls)
        self.assertNotEqual(dll.read_bytes(), (self.stage / components.RUNTIME / dll.name).read_bytes())

    def test_changed_model_requires_confirmation_before_download(self):
        self.previous()
        model = self.catalog['models']['tracking/tracking_0.pt.zip']
        self.payloads[model['url']] = b'new model'
        model.update(identity(b'new model'))
        self.manifest.write_text(json.dumps(self.catalog))
        self.assertEqual(21, components.main(self.args))
        self.assertIn('Confirm', self.error.read_text())
        self.assertEqual([], self.urls)
        self.assertFalse(self.stage.exists())
        self.assertEqual(0, components.main(self.args + ['--model-changes-approved']))
        self.assertEqual([model['url']], self.urls)

    def test_interruption_rolls_back_without_leaking_network_details(self):
        previous = self.previous()
        with patch('urllib.request.urlopen', side_effect=OSError('secret download URL')):
            self.assertEqual(1, components.main(self.args + ['--variant', 'cpu']))
        self.assertNotIn('secret', self.error.read_text())
        self.assertIn('offline', self.error.read_text())
        self.assertEqual('cu113', validate_runtime(previous)['variant'])
        self.assertFalse(self.stage.exists())
        self.assertFalse(list(self.root.glob('.rd-components-*')))
        self.assertEqual(0, components.main(self.args + ['--variant', 'cpu']))

    def test_wrong_wheel_or_model_payload_never_publishes_partial_stage(self):
        for item in (self.catalog['runtimes']['cpu'], next(iter(self.catalog['models'].values()))):
            with self.subTest(url=item['url']), patch.dict(self.payloads, {item['url']: b'bad'}):
                self.assertEqual(1, components.main(self.args))
                self.assertIn('checksum mismatch', self.error.read_text())
                self.assertFalse(self.stage.exists())
                self.assertFalse(list(self.root.glob('.rd-components-*')))
                self.error.unlink()

    def test_refuse_newer_install_existing_stage_and_overlapping_directory(self):
        self.previous()
        release = self.installed / 'release.json'
        release.write_text('{"version":"0.1.0"}')
        self.assertEqual(1, components.main(self.args))
        self.assertIn('newer', self.error.read_text())
        self.stage.mkdir()
        for stage in (self.stage, self.installed, self.installed / 'new'):
            with self.assertRaisesRegex(RuntimeError, 'staging folder'):
                components.prepare(self.manifest, self.installed, stage)
        self.assertEqual([], self.urls)

    def test_refuse_user_data_folder_without_reading_models(self):
        self.installed.mkdir()
        (self.installed / 'models').mkdir()
        with patch.object(components, '_contents') as read:
            self.assertEqual(1, components.main(self.args))
            self.assertEqual(1, components.main(['detect', '--installed', str(self.installed)]))
            read.assert_not_called()
        self.assertIn('program folder', self.error.read_text())
        self.assertFalse(self.stage.exists())
        self.assertEqual([], self.urls)

    def test_accept_leftover_installer_log(self):
        self.installed.mkdir()
        (self.installed / 'unins000.dat').touch()
        self.assertEqual(0, components.main(self.args))

    def test_refuse_missing_peak_wheel_space_before_download(self):
        runtime = self.catalog['runtimes']['cpu']
        expanded = sum(item['size'] for item in runtime['files'].values())
        with patch('shutil.disk_usage') as usage:
            enough = Mock(free=components.APP_RESERVE * 2)
            usage.side_effect = [enough, enough, Mock(free=expanded + runtime['size'] - 1)]
            self.assertEqual(1, components.main(self.args))
        self.assertIn('temporary disk space', self.error.read_text())
        self.assertEqual([], self.urls)

    def test_capacity_includes_installation_and_same_drive_stage(self):
        destination = Mock()
        destination.stat.return_value.st_dev = 1
        staging = Mock()
        with patch.object(components, '_check_space') as check:
            for drive, copies in ((1, 2), (2, 1)):
                staging.stat.return_value.st_dev = drive
                components._check_install_space(destination, staging, 500)
                check.assert_called_with(destination, components.APP_RESERVE + 500 * copies, 'installation')
        with patch('shutil.disk_usage', return_value=Mock(free=components.APP_RESERVE)):
            self.assertEqual(1, components.main(self.args))
        self.assertIn('installation disk space', self.error.read_text())
        self.assertEqual([], self.urls)

    def test_refuse_untrusted_catalog_before_download(self):
        runtime = self.catalog['runtimes']['cpu']
        model = next(iter(self.catalog['models'].values()))
        for part, replacement in [(self.catalog, {'platform': 'win32'}),
                                  (self.catalog, {'torch_version': 'other'}),
                                  (runtime, {'sha256': '0' * 64}),
                                  (runtime, {'url': 'https://other.invalid/wheel'}),
                                  (model, {'url': 'https://other.invalid/model'}),
                                  (model, {'size': components.MAX_MODEL_BYTES + 1}),
                                  (runtime['files'], {'../file.dll': identity(b'x')}),
                                  (runtime['files'], {'CON.dll': identity(b'x')})]:
            with self.subTest(replacement=replacement), patch.dict(part, replacement):
                self.manifest.write_text(json.dumps(self.catalog))
                self.assertEqual(1, components.main(self.args))
                self.assertFalse(self.stage.exists())
        self.assertEqual([], self.urls)

    def test_refuse_linked_program_folders(self):
        previous = self.previous()
        real = previous.with_name('original')
        previous.rename(real)
        try:
            previous.symlink_to(real, target_is_directory=True)
        except OSError:
            self.skipTest('Creating symlinks requires additional permissions.')
        self.assertEqual(1, components.main(self.args))
        self.assertIn('Linked', self.error.read_text())
        self.assertFalse(self.stage.exists())
        self.assertEqual([], self.urls)
