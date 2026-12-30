import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from package_assets import check_portable_zip, copy_release_files, copy_windows_notices, RELEASE_FILES


class PackageTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.source = self.root / 'source'
        self.source.mkdir()
        for name in RELEASE_FILES:
            (self.source / name).write_text('release file ' + name)

        self.manifest = {}
        self.models = self.source / 'models'
        for name in ('detection/WM', 'detection/beech', 'exclusion_mask/WM',
                     'exclusion_mask/beech', 'tracking/match'):
            relative = name + '.pt.zip'
            path = self.models / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
            self.manifest[relative] = {'sha256': hashlib.sha256(name.encode()).hexdigest()}
        (self.models / 'pretrained_models.txt').write_text('manifest')
        (self.models / 'detection' / 'researcher.pt.zip').write_bytes(b'local custom model')

    def package(self, installer=True):
        target = self.root / ('installed' if installer else 'portable')
        target.mkdir()
        copy_release_files(self.source, target, self.manifest, bundle_models=installer)
        return target

    def test_setup_contains_only_verified_release_files(self):
        installed = self.package()
        for name in (*RELEASE_FILES, 'models/pretrained_models.txt'):
            self.assertEqual((installed / name).read_bytes(), (self.source / name).read_bytes())
        weights = list((installed / 'models').rglob('*.pt.zip'))
        self.assertEqual(len(weights), 5)
        for name in self.manifest:
            self.assertEqual((installed / 'models' / name).read_bytes(), (self.models / name).read_bytes())

    def test_portable_archives_exclude_user_data_and_install_marker(self):
        portable = self.package(installer=False)
        (portable / 'licenses').mkdir()
        (portable / 'licenses' / 'Python.txt').write_text('test licence')
        archive = self.root / 'portable.zip'
        with zipfile.ZipFile(archive, 'w') as bundle:
            for path in portable.rglob('*'):
                if path.is_file():
                    bundle.write(path, path.relative_to(portable).as_posix())
        check_portable_zip(archive, self.source)
        with zipfile.ZipFile(archive, 'a') as bundle:
            bundle.writestr('INSTALL-MODE.txt', b'not portable')
        with self.assertRaisesRegex(ValueError, 'unexpected installer'):
            check_portable_zip(archive, self.source)

    def test_corrupted_archive_rejected(self):
        (self.models / 'tracking/match.pt.zip').write_bytes(b'corrupt')
        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            self.package()

    def test_missing_model_rejected(self):
        self.manifest.pop('tracking/match.pt.zip')
        with self.assertRaisesRegex(ValueError, 'five approved'):
            self.package()

    def test_missing_digest_rejected_even_for_portable(self):
        self.manifest['tracking/match.pt.zip']['sha256'] = None
        with self.assertRaisesRegex(ValueError, 'Invalid release model'):
            self.package(installer=False)

    def test_unexpected_path_rejected(self):
        self.manifest['tracking/../external.pt.zip'] = self.manifest.pop('tracking/match.pt.zip')
        with self.assertRaisesRegex(ValueError, 'Invalid release model'):
            self.package()

    def test_windows_notices_include_python_and_only_runtime_wheel_notices(self):
        try:
            from importlib import metadata
        except ImportError:
            import importlib_metadata as metadata

        class RuntimeWheel:
            version = '1.2.3'
            files = [Path('pkg.dist-info/LICENSE'), Path('pkg/NOTICE.txt'),
                     Path('pkg/ThirdPartyNotices.txt'), Path('pkg/LICENSES_bundled.txt'),
                     Path('pkg/LICENSE-APACHE-2.0.txt'), Path('pkg/THIRD_PARTY_NOTICES.md'),
                     Path('pkg/LICENSE-helper.py'), Path('pkg/ThirdPartyNotices.txt.exe'),
                     Path('pkg/index.py'), Path('../COPYING')]

            def locate_file(wheel, item):
                return self.source / item

        def find_wheel(name):
            if name == 'torch':
                return RuntimeWheel()
            raise metadata.PackageNotFoundError(name)

        for item in RuntimeWheel.files:
            path = self.source / item
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b'wheel notice')
        (self.source / 'LICENSE.txt').write_bytes(b'python notice')
        with patch.object(metadata, 'distribution', find_wheel), patch('sys.base_prefix', str(self.source)):
            copy_windows_notices(self.root)
        notices = self.root / 'licenses'
        self.assertEqual((notices / 'Python.txt').read_bytes(), b'python notice')
        self.assertEqual(sorted(p.name for p in notices.iterdir()), [
            'Python.txt', 'torch-1.2.3-1-LICENSE', 'torch-1.2.3-2-NOTICE.txt',
            'torch-1.2.3-3-ThirdPartyNotices.txt', 'torch-1.2.3-4-LICENSES_bundled.txt',
            'torch-1.2.3-5-LICENSE-APACHE-2.0.txt', 'torch-1.2.3-6-THIRD_PARTY_NOTICES.md',
        ])
