#!/bin/python
import os, shutil, sys, subprocess, json
import datetime
import argparse, zipfile
from package_assets import copy_release_files, copy_windows_notices
from runtime_manifest import validate_bundled_dlls, write_runtime_manifest
from backend.release import REPOSITORY, version_key

with open('release.json', encoding='utf-8') as release_source:
    release_metadata = json.load(release_source)
release_key = version_key(release_metadata.get('version')) if isinstance(release_metadata, dict) else None
if (release_key is None
        or release_metadata.get('channel') not in ('preview', 'stable')
        or (release_metadata['channel'] == 'preview') != (release_key[3] == 0)
        or release_metadata.get('repository') != REPOSITORY):
    raise SystemExit('release.json has invalid version, channel, or repository metadata.')

parser = argparse.ArgumentParser()
parser.add_argument('--zip', action='store_true')
parser.add_argument('--prune-torchlibs', action='store_true')
parser.add_argument('--installer-payload', action='store_true')
args = parser.parse_args()
if args.installer_payload and args.prune_torchlibs:
    parser.error('An installed package must include its complete PyTorch runtime.')
if args.installer_payload and args.zip:
    parser.error('Build the portable ZIP separately so it never contains an install marker.')
if args.installer_payload:
    import torch
    if sys.platform != 'win32' or torch.__version__ != '1.10.1+cu113' or torch.version.cuda != '11.3':
        parser.error('The Windows installer must include CPU and GPU support. Install '
                     'requirements-runtime-windows.txt after requirements.txt before building.')
if sys.platform == 'win32':
    try:
        import webview
        import pythonnet
    except ImportError as exc:
        parser.error('Install requirements-desktop-windows.txt before building: {}'.format(exc))
os.environ['DO_NOT_RELOAD'] = 'true'
from backend.app import App
from backend.settings import parse_pretrained_models_file
App().recompile_static(force=True)        #make sure the static/ folder is up to date

build_name = '%s_DigIT_RootDetector'%(datetime.datetime.now().strftime('%Y-%m-%d_%Hh%Mm%Ss') )
build_dir = (
    'builds/RootDetector-Windows-installer-payload'
    if args.installer_payload else 'builds/%s' % build_name
)
if os.path.exists(build_dir):
    parser.error('Build destination already exists: {}'.format(build_dir))

rc = subprocess.call(f'''pyinstaller --noupx                            \
              --hidden-import=sklearn.utils._cython_blas     \
              --hidden-import=skimage.io._plugins.tifffile_plugin   \
              --hidden-import=torchvision                           \
              --additional-hooks-dir=./hooks                        \
              --distpath {build_dir} main.py''')
if rc!=0:
    print(f'PyInstaller exited with code {rc}')
    sys.exit(rc)

if sys.platform == 'win32':
    desktop_command = [
        # Keep the host's dependencies unpacked. Self-extracting PyInstaller
        # launchers have been quarantined by Defender on the ML-Desk device.
        'pyinstaller', '--noupx', '--noconsole', '--onedir',
        '--name', 'RootDetector',
        '--icon', 'packaging/windows/RootDetector.ico',
        '--distpath', build_dir,
        'desktop_main.py',
    ]
    rc = subprocess.call(desktop_command)
    if rc != 0:
        raise SystemExit('Desktop host PyInstaller exited with code {}'.format(rc))
    host_dir = os.path.join(build_dir, 'RootDetector')
    for name in os.listdir(host_dir):
        destination = os.path.join(build_dir, name)
        if os.path.exists(destination):
            raise SystemExit('Desktop host output collides with package file: {}'.format(name))
        shutil.move(os.path.join(host_dir, name), destination)
    os.rmdir(host_dir)

shutil.copytree('static', build_dir+'/static')
copy_release_files('.', build_dir, parse_pretrained_models_file('models/pretrained_models.txt'),
                   bundle_models=args.installer_payload)
if sys.platform == 'win32':
    copy_windows_notices(build_dir)
if 'linux' in sys.platform:
    os.symlink('/main/main', build_dir+'/main.run')
elif not args.installer_payload:
    launcher = (
        '@echo off\n'
        'cd /d "%~dp0"\n'
        'set "ROOT_PATH=%~dp0"\n'
        'main\\main.exe %*\n'
        'pause\n'
    )
    open(build_dir+'/StartRootDetector.bat', 'w').write(launcher)

repository = os.environ.get('GITHUB_REPOSITORY', 'local/source build')
commit = os.environ.get('GITHUB_SHA', '')
if not commit:
    try:
        commit = subprocess.check_output(
            ['git', 'rev-parse', 'HEAD'],
            universal_newlines=True,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        commit = 'unknown'
run_id = os.environ.get('GITHUB_RUN_ID', 'local')
run_url = (
    'https://github.com/{}/actions/runs/{}'.format(repository, run_id)
    if run_id != 'local' and repository != 'local/source build'
    else 'local build'
)
build_info = (
    '{}\n'
    'Version: {}\n'
    'Repository: {}\n'
    'Commit: {}\n'
    'Build UTC: {}\n'
    'GitHub Actions run: {}\n'
    'Package: {}\n'
).format(
    'Root Detector Windows installer' if args.installer_payload else 'Root Detector portable build',
    release_metadata['version'],
    repository,
    commit,
    datetime.datetime.utcnow().replace(microsecond=0).isoformat() + 'Z',
    run_url,
    'per-user installer with five verified models, bundled PyTorch 1.10.1, CUDA 11.3 and CPU support'
    if args.installer_payload else 'full portable ZIP (the legacy partial update ZIP is not published)',
)
open(build_dir+'/BUILD-INFO.txt', 'w').write(build_info)
if args.installer_payload:
    torch_libs = os.path.join(build_dir, 'main', 'torch', 'lib')
    validate_bundled_dlls(os.path.join(os.path.dirname(torch.__file__), 'lib'), torch_libs)
    write_runtime_manifest(torch_libs, 'cu113')
    open(os.path.join(build_dir, 'INSTALL-MODE.txt'), 'w').write(
        'Installed Root Detector; per-user data is stored under LOCALAPPDATA.\n'
    )
shutil.rmtree('./build')
os.remove('./main.spec')
if sys.platform == 'win32':
    os.remove('./RootDetector.spec')

if args.prune_torchlibs:
    print('Removing PyTorch binaries...')
    shutil.rmtree(build_dir+'/main/torch/lib')
elif sys.platform == 'win32' and not args.installer_payload:
    import torch
    variant = 'cu113' if torch.version.cuda == '11.3' else 'cpu'
    write_runtime_manifest(os.path.join(build_dir, 'main', 'torch', 'lib'), variant)


# The desktop host and backend must always be updated together.
if args.zip:
    shutil.rmtree(build_dir+'/cache', ignore_errors=True)
    print('Zipping full package...')
    shutil.make_archive(build_dir, "zip", build_dir)
    if sys.platform == 'win32':
        with zipfile.ZipFile(build_dir + '.zip') as archive:
            launchers = {
                name for name in archive.namelist()
                if '/' not in name and name.lower().endswith('.bat')
            }
        if launchers != {'StartRootDetector.bat'}:
            raise RuntimeError('Portable ZIP must contain only StartRootDetector.bat.')
        if 'RootDetector.exe' not in archive.namelist():
            raise RuntimeError('Portable ZIP is missing the single-window launcher.')


print('Done')
