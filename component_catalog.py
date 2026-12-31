"""Build-time inventory for the Windows installers; no imports of Torch or the app."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import zipfile

from runtime_manifest import MANIFEST_NAME, TORCH_VERSION, required_dlls, sha256_file
from windows_components import (MAX_WHEEL_BYTES, WHEEL_SHA256, WHEEL_URLS,
                                download_wheel, iter_runtime_files, validate_catalog)


VARIANTS = ('cpu', 'cu113')
WHEELS = Path('builds/wheels')
HELPER = Path('builds/RootDetector-Windows-component-helper')
CATALOG = Path('builds/RootDetector-Windows-components.json')
ONLINE = Path('builds/RootDetector-Windows-online-payload')
OFFLINE = Path('builds/RootDetector-Windows-installer-payload')
LIBRARY_DIR = Path('main/torch/lib')


def wheel_path(directory, variant):
    return Path(directory) / 'torch-{}+{}-cp37-cp37m-win_amd64.whl'.format(TORCH_VERSION, variant)


def verified_wheel(path, variant):
    return (path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= MAX_WHEEL_BYTES
            and sha256_file(path) == WHEEL_SHA256[variant])


def fetch_wheels(directory=WHEELS):
    """Cache only fully verified wheels, independently of pip's HTTP cache."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for variant in VARIANTS:
        wheel = wheel_path(directory, variant)
        if wheel.is_symlink():
            raise RuntimeError('Refusing to use a linked build dependency: ' + wheel.name)
        if not verified_wheel(wheel, variant):
            with tempfile.TemporaryDirectory(dir=str(directory)) as temp:
                staged = Path(temp) / wheel.name
                download_wheel(variant, staged)
                if not verified_wheel(staged, variant):
                    raise RuntimeError('Build dependency checksum mismatch: ' + wheel.name)
                os.replace(str(staged), str(wheel))
        print('Verified', wheel, wheel.stat().st_size, 'bytes')


def wheel_catalog(directory, variant):
    """Hash the files Setup will use, never hashes taken from an installed profile."""
    path = wheel_path(directory, variant)
    if not verified_wheel(path, variant):
        raise RuntimeError('Missing or damaged build dependency: ' + path.name)
    files = {}
    with zipfile.ZipFile(str(path)) as wheel:
        for name, entry in iter_runtime_files(wheel):
            digest = hashlib.sha256()
            with wheel.open(entry) as source:
                for block in iter(lambda: source.read(1024 * 1024), b''):
                    digest.update(block)
            files[name] = {'size': entry.file_size, 'sha256': digest.hexdigest()}
    if not required_dlls(variant).issubset(files):
        raise ValueError('Required DLLs missing from ' + path.name)
    return {
        'url': WHEEL_URLS['torch=={}+{}'.format(TORCH_VERSION, variant)],
        'sha256': WHEEL_SHA256[variant], 'size': path.stat().st_size, 'files': files,
    }


def make_catalog(version, wheels, models, verified_manifest):
    """Use only the five entries from the application's pinned model manifest."""
    assets = {}
    for relative, model in verified_manifest.items():
        path = Path(models) / relative
        if not path.is_file() or path.is_symlink() or sha256_file(path) != model['sha256']:
            raise ValueError('Missing or changed release model: ' + relative)
        assets[relative] = dict(model, size=path.stat().st_size)
    if len(assets) != 5:
        raise ValueError('Expected exactly five verified model archives.')
    result = {
        'schema': 1, 'app_version': version, 'platform': 'win_amd64',
        'torch_version': TORCH_VERSION, 'models_version': 'models-v1',
        'runtimes': {variant: wheel_catalog(wheels, variant) for variant in VARIANTS},
        'models': assets,
    }
    validate_catalog(result)
    return result


def check_runtime_files(runtime, catalog):
    """Setup must not depend on DLLs that only exist on the build machine."""
    expected = catalog['runtimes'][runtime['variant']]['files']
    packaged = runtime['files']
    for name in set(packaged) | set(expected):
        if name.lower().endswith('.dll') and expected.get(name) != packaged.get(name):
            raise ValueError('Packaged DLL does not match the pinned wheel: ' + name)


def check_pair(online, offline):
    """Catch stale app-only outputs from a different release or workflow run."""
    online, offline = Path(online), Path(offline)
    for name in ('release.json', 'models/pretrained_models.txt'):
        if (online / name).read_bytes() != (offline / name).read_bytes():
            raise ValueError('Installer payloads disagree on ' + name)
    keys = ('Version: ', 'Repository: ', 'Commit: ', 'GitHub Actions run: ')

    def provenance(payload):
        lines = (payload / 'BUILD-INFO.txt').read_text().splitlines()
        return [line for line in lines if line.startswith(keys)]

    source = provenance(online)
    if len(source) != len(keys) or source != provenance(offline):
        raise ValueError('Installer payloads have inconsistent build provenance.')


def write_json(path, data):
    with Path(path).open('x', encoding='utf-8', newline='\n') as out:
        json.dump(data, out, sort_keys=True, indent=2)
        out.write('\n')


def trim_build_libraries(payload, online=False):
    """Remove only build products from a fresh PyInstaller staging directory."""
    payload = Path(payload)
    libs = payload / LIBRARY_DIR
    for path in (payload, libs.parent.parent, libs.parent, libs):
        if path.is_symlink() or not path.is_dir():
            raise ValueError('Expected a regular staged directory: ' + str(path))
    if (libs / MANIFEST_NAME).exists() or (payload / 'INSTALL-MODE.txt').exists():
        raise ValueError('Expected a fresh staging directory, not an installed payload.')
    excluded = {}
    for file in libs.iterdir():
        if file.is_symlink() or not file.is_file():
            raise ValueError('Unexpected packaged Torch entry: ' + file.name)
        if online or file.suffix.lower() == '.lib':
            excluded[file.name] = file.stat().st_size
    if online:
        # This build obtains its chosen runtime during Setup, not on first launch.
        shutil.rmtree(str(libs))
    else:
        for name in excluded:
            (libs / name).unlink()
    return excluded


def directory_bytes(directory):
    return sum(path.stat().st_size for path in Path(directory).rglob('*') if path.is_file())


def size_report(payload):
    return payload.with_name(payload.name.replace('-payload', '-sizes.json'))


def include_cuda_notices(online, offline):
    """Keep the original CPU notices and ship the CUDA wheel's notices too."""
    for path in (offline / 'licenses').glob('torch-*+cu113-*'):
        with path.open('rb') as src, (online / 'licenses' / path.name).open('xb') as dst:
            shutil.copyfileobj(src, dst)
    report_path = size_report(online)
    report = json.loads(report_path.read_text(encoding='utf-8'))
    report['payload_bytes'] = directory_bytes(online)
    with tempfile.TemporaryDirectory(dir=str(online.parent)) as tmp:
        staged = Path(tmp) / report_path.name
        write_json(staged, report)
        os.replace(str(staged), str(report_path))


def measure_payload(payload, excluded, online=False):
    payload = Path(payload)
    report = {
        'payload_bytes': directory_bytes(payload),
        'runtime_bytes': directory_bytes(payload / LIBRARY_DIR),
        'excluded_bytes': sum(excluded.values()),
        'excluded_files': excluded,
    }
    if online:
        report['helper_bytes'] = directory_bytes(HELPER)
    print('Payload:', report['payload_bytes'], 'bytes; excluded:', report['excluded_bytes'], 'bytes.')
    write_json(size_report(payload), report)


def check_online_payload(payload, helper):
    """Catch accidental collection of the heavyweight dependencies before compression."""
    payload, helper = Path(payload), Path(helper)
    for path in (payload / 'RootDetector.exe', payload / 'main/main.exe', payload / 'ONLINE-MODE.txt',
                 payload / 'INSTALL-MODE.txt', helper / 'RootDetectorComponents.exe'):
        if not path.is_file():
            raise ValueError('Incomplete online package: ' + str(path))
    if ((payload / LIBRARY_DIR).exists() or any(payload.glob('*.bat')) or any(payload.rglob('*.pt.zip'))
            or list((payload / 'models').iterdir()) != [payload / 'models/pretrained_models.txt']):
        raise ValueError('Online build must not bundle the portable launcher, runtime or model archives.')
    core_dlls = required_dlls('cu113')
    for path in payload.rglob('*.dll'):
        if path.name.lower() in core_dlls:
            raise ValueError('A duplicate PyTorch DLL could override the selected runtime: ' + str(path))
    if (helper / 'torch').exists() or directory_bytes(helper) > 80 * 1024 * 1024:
        raise ValueError('Unexpected dependencies in the component helper.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('fetch-wheels',))
    parser.parse_args()
    fetch_wheels()
