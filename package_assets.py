"""Release payload assembly; never package a developer's personal model directory."""
from collections import Counter
from pathlib import Path
import re
import shutil
import sys
import zipfile

from runtime_manifest import sha256_file


RELEASE_FILES = ('release.json', 'LICENSE', 'THIRD_PARTY_NOTICES.md', 'MODELS.md')
MODEL_COUNTS = {'detection': 2, 'exclusion_mask': 2, 'tracking': 1}


def copy_release_files(source, output, manifest, bundle_models):
    """Keep manifests identical, but ship verified weights only with Setup."""
    source, output = Path(source), Path(output)
    for name in RELEASE_FILES:
        shutil.copyfile(source / name, output / name)
    models = output / 'models'
    models.mkdir()
    shutil.copyfile(source / 'models' / 'pretrained_models.txt', models / 'pretrained_models.txt')

    kinds = Counter()
    for relative, metadata in manifest.items():
        match = re.fullmatch(r'([a-z_]+)/([A-Za-z0-9_-][A-Za-z0-9_.-]*\.pt\.zip)', relative)
        digest = metadata.get('sha256')
        if not match or match[1] not in MODEL_COUNTS or not re.fullmatch('[a-f0-9]{64}', digest or ''):
            raise ValueError('Invalid release model or checksum: {}'.format(relative))
        kinds[match[1]] += 1
        if bundle_models:
            destination = models / relative
            destination.parent.mkdir(exist_ok=True)
            # Exclusive create also catches case collisions on Windows.
            with (source / 'models' / relative).open('rb') as src, destination.open('xb') as dst:
                shutil.copyfileobj(src, dst)
            if sha256_file(destination) != digest:
                raise ValueError('Packaged model checksum mismatch: {}'.format(relative))
    if kinds != MODEL_COUNTS:
        raise ValueError('Expected the five approved release models; got {}'.format(dict(kinds)))


def copy_windows_notices(output):
    """Retain the Python licence and notices supplied with runtime wheels."""
    try:
        from importlib.metadata import distribution, PackageNotFoundError
    except ImportError:  # Python 3.7
        from importlib_metadata import distribution, PackageNotFoundError

    notices = Path(output) / 'licenses'
    notices.mkdir(exist_ok=True)
    shutil.copyfile(Path(sys.base_prefix) / 'LICENSE.txt', notices / 'Python.txt')
    # Never include packages unrelated to the application from the build machine.
    packages = (
        'torch torchvision onnxruntime numpy scipy scikit-image Pillow PyWavelets '
        'imageio matplotlib networkx protobuf cloudpickle Flask Werkzeug Jinja2 '
        'MarkupSafe itsdangerous click typing-extensions zipp importlib-metadata '
        'pywebview pythonnet clr-loader cffi pycparser bottle proxy-tools '
        'pyinstaller setuptools packaging pyparsing python-dateutil cycler '
        'fonttools kiwisolver six colorama pywin32-ctypes'
    )
    for name in packages.split():
        try:
            dist = distribution(name)
        except PackageNotFoundError:
            continue
        copied = 0
        for item in dist.files or ():
            if item.is_absolute() or '..' in item.parts:
                continue
            if not re.fullmatch(
                    r'(?:licen[cs]es?|copying|notices?|third[-_]?party[-_]?notices?)(?:\.(?:txt|md|rst))?'
                    r'|licen[cs]e(?:s_bundled|-[a-z0-9][a-z0-9._-]*)\.txt',
                    item.name, re.IGNORECASE):
                continue
            original = Path(dist.locate_file(item))
            if original.is_file():
                copied += 1
                target = '{}-{}-{}-{}'.format(name, dist.version, copied, item.name)
                shutil.copyfile(original, notices / target)
        if not copied:
            print('Review licence separately (no wheel notice):', name, dist.version)


def check_portable_zip(path, source='.'):
    """Verify the actual downloadable archive, not just its build directory."""
    manifest = 'models/pretrained_models.txt'
    with zipfile.ZipFile(path) as archive:
        names = {name for name in archive.namelist() if not name.endswith('/')}
        if archive.testzip() is not None:
            raise ValueError('Portable ZIP failed its CRC check.')
        if 'INSTALL-MODE.txt' in names or {n for n in names if n.startswith('models/')} != {manifest}:
            raise ValueError('Portable ZIP contains unexpected installer or user-model files.')
        for name in (*RELEASE_FILES, manifest):
            if archive.read(name) != (Path(source) / name).read_bytes():
                raise ValueError('Portable ZIP differs from source: {}'.format(name))
        if not archive.read('licenses/Python.txt'):
            raise ValueError('Missing Python runtime licence.')
