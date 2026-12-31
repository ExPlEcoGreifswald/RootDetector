"""Prepare Windows PyTorch DLLs before importing torch."""
import os
import shutil
import sys
import tempfile
import zipfile

from runtime_manifest import validate_runtime, write_runtime_manifest
from windows_components import (
    WHEEL_URLS, WHEEL_SHA256, download_wheel, is_nvidia_gpu_present, iter_runtime_files,
)


def guess_torch_url() -> str:
    if is_nvidia_gpu_present():
        return WHEEL_URLS['torch==1.10.1+cu113']
    else:
        return WHEEL_URLS['torch==1.10.1+cpu']


def download_and_extract_pytorch_libs(destination: str) -> None:
    """Stream, authenticate and stage DLLs before replacing a portable runtime.

    A failed download leaves the previous runtime untouched. Staging and the
    destination share a filesystem; an interrupted swap is recovered next start.
    """
    url = guess_torch_url()
    variant = 'cu113' if url == WHEEL_URLS['torch==1.10.1+cu113'] else 'cpu'
    torch_root = os.path.join(destination, 'torch')
    os.makedirs(torch_root, exist_ok=True)
    library_dir = os.path.join(torch_root, 'lib')
    backup_dir = os.path.join(torch_root, 'lib.previous')
    if os.path.isdir(backup_dir) and not os.path.exists(library_dir):
        os.replace(backup_dir, library_dir)
    if os.path.exists(backup_dir):
        raise RuntimeError('A previous runtime update needs recovery. Close other '
                           'Root Detector copies and re-extract the portable package.')
    print('Downloading verified PyTorch {} runtime ...'.format(variant))
    with tempfile.TemporaryDirectory(prefix='.runtime-', dir=torch_root) as temporary:
        wheel_path = os.path.join(temporary, 'torch.whl')
        download_wheel(variant, wheel_path)
        staged_libs = os.path.join(temporary, 'lib')
        os.mkdir(staged_libs)
        with zipfile.ZipFile(wheel_path) as archive:
            for name, entry in iter_runtime_files(archive):
                with archive.open(entry) as source, open(os.path.join(staged_libs, name), 'wb') as target:
                    shutil.copyfileobj(source, target, length=1024 * 1024)
        write_runtime_manifest(staged_libs, variant)
        validate_runtime(staged_libs, required_variant=variant)
        if os.path.exists(library_dir):
            os.replace(library_dir, backup_dir)
        try:
            os.replace(staged_libs, library_dir)
        except OSError:
            if os.path.exists(backup_dir) and not os.path.exists(library_dir):
                os.replace(backup_dir, library_dir)
            raise
        if os.path.isdir(backup_dir):
            shutil.rmtree(backup_dir)


def ensure_torch() -> None:
    """Check bundled installed DLLs or provision verified portable DLLs."""
    if sys.argv[0].endswith('.py') or sys.platform != 'win32':
        return
    executable_dir = os.path.dirname(os.path.abspath(sys.executable))
    library_dir = os.path.join(executable_dir, 'torch', 'lib')
    if os.environ.get('ROOTDETECTOR_INSTALLED') == '1':
        try:
            # Only online Setup permits an explicitly selected CPU-only runtime.
            # Offline Setup must continue to carry the complete CUDA-capable set.
            marker = os.path.join(os.path.dirname(executable_dir), 'ONLINE-MODE.txt')
            validate_runtime(library_dir, required_variant=None if os.path.isfile(marker) else 'cu113')
        except RuntimeError as exc:
            raise RuntimeError('{} Reinstall Root Detector.'.format(exc)) from exc
        return
    try:
        validate_runtime(library_dir)
        return
    except RuntimeError:
        download_and_extract_pytorch_libs(executable_dir)
