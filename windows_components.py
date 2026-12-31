"""Prepare pinned Windows components without importing Torch or the app.

Setup embeds the catalog. Only the complete, verified stage is handed to
the installer; provisioning never writes into an installation or user data.
"""
import argparse
from collections import Counter
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
import zlib

from runtime_manifest import MANIFEST_NAME, TORCH_VERSION, required_dlls, validate_runtime


WHEEL_URLS = {
    'torch==1.10.1+cpu': 'https://download.pytorch.org/whl/cpu/torch-1.10.1%2Bcpu-cp37-cp37m-win_amd64.whl',
    'torch==1.10.1+cu113': 'https://download.pytorch.org/whl/cu113/torch-1.10.1%2Bcu113-cp37-cp37m-win_amd64.whl',
}
# SHA-256 values from the official PyTorch CPU/cu113 wheel indexes.
WHEEL_SHA256 = {
    'cpu': '4aaf4aacfb85dc9273032d184b39c32c65f45362a0cc80c2bbb83673db6a4dd0',
    'cu113': '1db379fd49122aae782ef06b538a8b15a1f438bb47be0e35a3e9c01d6171eafc',
}
MAX_WHEEL_BYTES = 3 * 1024 ** 3
MAX_EXPANDED_BYTES = 6 * 1024 ** 3
MAX_MODEL_BYTES = 256 * 1024 ** 2
APP_RESERVE = 600 * 1024 ** 2
MODEL_ROOT = 'https://github.com/ExPlEcoGreifswald/RootDetector/releases/download/'
MODEL_COUNTS = {'detection': 2, 'exclusion_mask': 2, 'tracking': 1}
RUNTIME = Path('main') / 'torch' / 'lib'
DIGEST = re.compile(r'[a-f0-9]{64}')
# Matches backend.release without importing the application into the helper.
VERSION = re.compile(r'v?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-rc\.([1-9][0-9]*))?')


class ModelChange(RuntimeError):
    """Setup must explicitly ask before installing different scientific weights."""


def _require(ok, message):
    if not ok:
        raise RuntimeError(message)


def _progress(message):
    if sys.stdout is not None:
        print(message, flush=True)


def _safe_filename(name):
    return (re.fullmatch(r'[A-Za-z0-9_+-][A-Za-z0-9_.+-]*', name)
            and not name.endswith('.')
            and not re.fullmatch(r'CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]', name.split('.')[0].upper()))


def iter_runtime_files(archive):
    """Yield the same validated, flat runtime subset at build and install time."""
    seen = set()
    expanded = 0
    for entry in archive.infolist():
        if not entry.filename.startswith('torch/lib/') or entry.is_dir():
            continue
        name = entry.filename[len('torch/lib/'):]
        _require(_safe_filename(name) and name.lower() not in seen
                 and name.lower() != MANIFEST_NAME and not stat.S_ISLNK(entry.external_attr >> 16),
                 'Invalid filename in PyTorch runtime archive.')
        seen.add(name.lower())
        expanded += entry.file_size
        _require(expanded <= MAX_EXPANDED_BYTES, 'PyTorch libraries exceeded the expected size limit.')
        if not name.lower().endswith('.lib'):
            yield name, entry


def _stream(source, target, limit, expected=None, label=None):
    total = 0
    digest = hashlib.sha256()
    next_report = 64 * 1024 ** 2
    for block in iter(lambda: source.read(1024 * 1024), b''):
        total += len(block)
        _require(total <= limit, 'Component exceeded its size limit.')
        digest.update(block)
        target.write(block)
        if label and total >= next_report:
            amount = '{}%'.format(100 * total // expected) if expected else '{} MiB'.format(total >> 20)
            _progress('{}: {}'.format(label, amount))
            next_report += 64 * 1024 ** 2
    return total, digest.hexdigest()


def _download(url, destination, sha256, limit, size, label):
    _progress('Downloading {} ...'.format(label))
    with urllib.request.urlopen(url, timeout=60) as source, open(destination, 'xb') as target:
        count, digest = _stream(source, target, size or limit, size, label)
    _require(digest == sha256 and (size is None or count == size),
             '{} checksum mismatch. Retry or use the offline installer.'.format(label))
    return count


def download_wheel(variant, destination, expected_size=None):
    """Download only the application's pinned CPython 3.7 x64 wheel."""
    _require(variant in WHEEL_SHA256 and
             (expected_size is None or 0 < expected_size <= MAX_WHEEL_BYTES), 'Invalid runtime selection.')
    return _download(WHEEL_URLS['torch==' + TORCH_VERSION + '+' + variant], destination,
                     WHEEL_SHA256[variant], MAX_WHEEL_BYTES, expected_size, 'PyTorch ' + variant)


def _version(version):
    match = isinstance(version, str) and len(version) <= 64 and VERSION.fullmatch(version)
    _require(match, 'Invalid application version. Check the installer.')
    major, minor, patch, rc = match.groups()
    return int(major), int(minor), int(patch), rc is None, int(rc or 0)


def _validate_identity(entry, limit):
    _require(isinstance(entry, dict) and type(entry.get('size')) is int
             and 0 < entry['size'] <= limit and DIGEST.fullmatch(entry.get('sha256', '')),
             'Missing or invalid component size or checksum.')


def validate_catalog(catalog):
    """The catalog comes from Setup, never from a previous installation or a feed."""
    _require(type(catalog.get('schema')) is int and catalog['schema'] == 1
             and catalog.get('platform') == 'win_amd64'
             and catalog.get('torch_version') == TORCH_VERSION
             and set(catalog['runtimes']) == set(WHEEL_SHA256), 'Incompatible component catalog.')
    _version(catalog['app_version'])
    for variant, runtime in catalog['runtimes'].items():
        _validate_identity(runtime, MAX_WHEEL_BYTES)
        files = runtime['files']
        _require(runtime['url'] == WHEEL_URLS['torch==' + TORCH_VERSION + '+' + variant]
                 and runtime['sha256'] == WHEEL_SHA256[variant]
                 and required_dlls(variant).issubset(files)
                 and len(set(name.lower() for name in files)) == len(files), 'Invalid runtime catalog.')
        for name, entry in files.items():
            _require(_safe_filename(name) and not name.lower().endswith('.lib')
                     and name.lower() != MANIFEST_NAME, 'Invalid runtime name.')
            _validate_identity(entry, MAX_EXPANDED_BYTES)
        _require(sum(item['size'] for item in files.values()) <= MAX_EXPANDED_BYTES,
                 'Runtime exceeds the expansion limit.')
    models = catalog['models']
    _require(re.fullmatch(r'models-v[0-9]+', catalog['models_version'])
             and Counter(path.split('/')[0] for path in models) == MODEL_COUNTS
             and len(set(path.lower() for path in models)) == len(models), 'Invalid reference model set.')
    for path, model in models.items():
        _validate_identity(model, MAX_MODEL_BYTES)
        _, name = path.split('/', 1)
        _require(_safe_filename(name) and name.endswith('.pt.zip')
                 and model['url'] == MODEL_ROOT + catalog['models_version'] + '/' + name,
                 'Invalid reference model name or release URL.')


def _check_path(path):
    """Do not follow symlinks, Windows junctions or other reparse points."""
    for part in reversed((path,) + tuple(path.parents)):
        if os.name == 'nt':
            # Python 3.7's lstat alone can follow NTFS junctions.
            import ctypes
            attributes = ctypes.windll.kernel32.GetFileAttributesW(str(part))
            linked = attributes != -1 and attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
        elif part in (path, path.parent):
            linked = part.is_symlink()
        else:
            continue  # macOS temp roots can themselves contain symlinks.
        _require(not linked, 'Linked component paths are not supported. Choose a local folder.')


def _existing(root, relative):
    path = root / relative
    if os.name != 'nt':
        for part in reversed(tuple(Path(relative).parents)):
            _check_path(root / part)
    _check_path(path)
    return path


def _check_program_directory(installed):
    """Never use a profile's models or settings as a previous installation."""
    _check_path(installed)
    if not installed.exists():
        return
    if (_existing(installed, 'INSTALL-MODE.txt').is_file()
            and _existing(installed, 'RootDetector.exe').is_file()):
        return
    # An uninstall can leave bookkeeping files, but no runtime or model data.
    _require(installed.is_dir() and all(
        re.fullmatch(r'unins[0-9]+\.(dat|log|msg)', item.name, re.I) and item.is_file()
        for item in installed.iterdir()),
        'Choose an empty folder or the existing Root Detector program folder, not the user data folder.')


def _contents(path):
    with path.open('rb') as source:
        raw = source.read(1024 * 1024 + 1)
    _require(len(raw) <= 1024 * 1024, 'Oversized component metadata.')
    return raw.decode('utf-8-sig')


def is_nvidia_gpu_present():
    """Check NVIDIA hardware without depending on deprecated WMIC alone."""
    probes = [
        ('nvidia-smi.exe', ['nvidia-smi', '--query-gpu=name', '--format=csv,noheader']),
        ('WindowsPowerShell/v1.0/powershell.exe', [
            'powershell', '-NoProfile', '-NonInteractive', '-Command',
            '(Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name) -join "`n"']),
        ('wbem/wmic.exe', ['wmic', 'path', 'win32_videocontroller', 'get', 'name']),
    ]
    for program, command in probes:
        options = {}
        if os.name == 'nt':
            # Setup must not execute a similarly named program in Downloads.
            system = Path(os.environ['SystemRoot']) / 'System32'
            options.update(executable=str(system / program), cwd=str(system),
                           creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            gpu = subprocess.check_output(command, stderr=subprocess.STDOUT, timeout=10, **options)
        except (OSError, subprocess.TimeoutExpired, subprocess.CalledProcessError):
            continue
        if b'nvidia' in gpu.lower():
            return True
    return False


def detect(installed):
    """Keep the previous choice, even when a GPU is temporarily unavailable."""
    _check_program_directory(installed)
    if (_existing(installed, 'INSTALL-MODE.txt').is_file()
            and not _existing(installed, 'ONLINE-MODE.txt').is_file()):
        # All previous offline installs include CUDA, even if the manifest
        # or libraries were subsequently lost and need a repair.
        return 'cu113'
    path = _existing(installed, RUNTIME / MANIFEST_NAME)
    if path.is_file():
        try:
            variant = json.loads(_contents(path))['variant']
            if variant in WHEEL_SHA256:
                return variant  # a hint, never permission to trust the binaries
        except (ValueError, KeyError, TypeError):
            pass
    if _existing(installed, RUNTIME / 'torch_cuda.dll').is_file():
        return 'cu113'
    return 'cu113' if is_nvidia_gpu_present() else 'cpu'


def _check_update(installed, catalog, approved):
    previous = _existing(installed, 'release.json')
    if previous.is_file():
        old = json.loads(_contents(previous))['version']
        _require(_version(old) <= _version(catalog['app_version']),
                 'A newer Root Detector is installed. Download a newer installer.')
    previous = _existing(installed, 'models/pretrained_models.txt')
    if previous.is_file() and not approved:
        # A missing/damaged individual archive is a repair, not a model change.
        try:
            records = [line.split(' : ') for line in _contents(previous).splitlines()
                       if line.strip() and not line.lstrip().startswith('#')]
            old = {name.strip(): digest.strip() for name, _, digest in records}
        except ValueError:
            raise ModelChange('Cannot compare previous models. Confirm the model change before continuing.')
        expected = {name: data['sha256'] for name, data in catalog['models'].items()}
        if len(records) != len(old) or old != expected:
            raise ModelChange('The reference model set differs. Confirm the model change before continuing.')


def _reuse(source, target, identity):
    """Hash the actual bytes copied, ignoring any existing local checksum files."""
    if not source.is_file() or source.stat().st_size != identity['size']:
        return False
    with source.open('rb') as reader, target.open('xb') as writer:
        size, digest = _stream(reader, writer, identity['size'])
    if size != identity['size'] or digest != identity['sha256']:
        target.unlink()  # only this attempt's new working file
        return False
    return True


def _check_space(directory, size, purpose='temporary'):
    available = shutil.disk_usage(str(directory)).free
    _require(available >= size,
             'Not enough {} disk space. Free at least {} MiB and retry.'.format(
                 purpose, max(1, (size - available + 1024 ** 2 - 1) // 1024 ** 2)))


def _check_install_space(installed, stage_dir, size):
    # The existing runtime stays in place for rollback. During the final copy
    # the complete stage also still exists, possibly on the same volume.
    while not installed.exists():
        _require(installed.parent != installed, 'The installation drive is unavailable.')
        installed = installed.parent
    _require(installed.is_dir(), 'Choose a directory for the installation.')
    same = installed.stat().st_dev == stage_dir.stat().st_dev
    _check_space(stage_dir, size)
    _check_space(installed, size + APP_RESERVE + (size if same else 0), 'installation')


def _stage_runtime(installed, work, destination, variant, runtime):
    lib = destination / RUNTIME
    lib.mkdir(parents=True)
    files = runtime['files']
    _progress('Checking installed PyTorch {} libraries ...'.format(variant))
    missing = {name for name, entry in files.items()
               if not _reuse(_existing(installed, RUNTIME / name), lib / name, entry)}
    if missing:
        # Already copied files occupy space. Allow for both the downloaded wheel
        # and the remaining uncompressed files before starting a large transfer.
        _check_space(work, runtime['size'] + sum(files[name]['size'] for name in missing))
        wheel = work / 'runtime.whl'
        download_wheel(variant, wheel, runtime['size'])
        _progress('Extracting verified PyTorch libraries ...')
        with zipfile.ZipFile(wheel) as archive:
            entries = dict(iter_runtime_files(archive))
            _require(entries.keys() == files.keys(), 'Wheel files differ from the installer catalog.')
            for name in missing:
                info = entries[name]
                _require(info.file_size == files[name]['size'], 'Unexpected library size.')
                with archive.open(info) as reader, (lib / name).open('xb') as writer:
                    _stream(reader, writer, info.file_size)
        wheel.unlink()
    else:
        _progress('Reusing the installed runtime. No runtime download required.')
    # Pin every installed file to the catalog, not a locally generated identity.
    (lib / MANIFEST_NAME).write_text(json.dumps({
        'schema': 1, 'torch_version': TORCH_VERSION, 'variant': variant, 'files': files,
    }, sort_keys=True), encoding='utf-8')
    validate_runtime(str(lib), required_variant=variant)


def prepare(manifest, installed, stage, variant='auto', model_changes_approved=False):
    _require(struct.calcsize('P') == 8, 'Root Detector requires 64-bit Windows.')
    installed, stage = (Path(os.path.abspath(p)) for p in (installed, stage))
    _check_program_directory(installed)
    _check_path(stage)
    _require(installed != stage and installed not in stage.parents and stage not in installed.parents
             and not stage.exists(), 'Choose a new staging folder separate from the installation.')
    catalog = json.loads(_contents(Path(manifest)))
    validate_catalog(catalog)
    _check_update(installed, catalog, model_changes_approved)
    if variant == 'auto':
        variant = detect(installed)
    runtime = catalog['runtimes'][variant]
    required = sum(item['size'] for item in runtime['files'].values())
    required += sum(item['size'] for item in catalog['models'].values())
    _check_install_space(installed, stage.parent, required)
    with tempfile.TemporaryDirectory(prefix='.rd-components-', dir=str(stage.parent)) as temp:
        work = Path(temp)
        destination = work / 'ready'
        _stage_runtime(installed, work, destination, variant, runtime)
        for path, model in catalog['models'].items():
            target = destination / 'models' / path
            target.parent.mkdir(parents=True, exist_ok=True)
            source = _existing(installed, 'models/' + path)
            if _reuse(source, target, model):
                _progress('Reusing verified ' + target.name)
            else:
                _download(model['url'], target, model['sha256'], MAX_MODEL_BYTES, model['size'], target.name)
        destination.rename(stage)
    _progress('All components verified.')
    return variant


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    detect_parser = actions.add_parser('detect')
    detect_parser.add_argument('--installed', type=Path, required=True)
    setup = actions.add_parser('prepare')
    setup.add_argument('--manifest', type=Path, required=True)
    setup.add_argument('--installed', type=Path, required=True)
    setup.add_argument('--stage', type=Path, required=True)
    setup.add_argument('--variant', default='auto', choices=['auto', 'cpu', 'cu113'])
    setup.add_argument('--error-file', type=Path)
    setup.add_argument('--model-changes-approved', action='store_true')
    args = parser.parse_args(argv)
    status = 1
    try:
        if args.action == 'detect':
            return 10 if detect(args.installed) == 'cu113' else 0
        prepare(args.manifest, args.installed, args.stage, args.variant, args.model_changes_approved)
        return 0
    except ModelChange as error:
        status = 21
        message = str(error)
    except RuntimeError as error:
        message = str(error)
    except (OSError, http.client.HTTPException):
        message = 'Cannot prepare components. Check disk space, permissions and internet access, or use offline Setup.'
    except (ValueError, TypeError, KeyError, AttributeError, EOFError, zipfile.BadZipFile, zlib.error):
        message = 'Incompatible or damaged package. Download Root Detector Setup again.'
    _progress(message)
    if args.action == 'prepare' and args.error_file and args.error_file.parent == args.stage.parent:
        try:
            _check_path(args.error_file)
            error_path = args.error_file.resolve()
            if (args.installed.resolve() not in error_path.parents
                    and error_path not in (args.installed.resolve(), args.stage.resolve())):
                with args.error_file.open('x', encoding='utf-8') as output:
                    output.write(message)
        except (OSError, RuntimeError):
            pass
    return status


if __name__ == '__main__':
    sys.exit(main())
