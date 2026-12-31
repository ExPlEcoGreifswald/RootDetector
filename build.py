#!/bin/python
import os, shutil, sys, subprocess, json
import datetime
import argparse, zipfile
from pathlib import Path
import tempfile
import component_catalog as components
from package_assets import copy_release_files, copy_windows_notices
from runtime_manifest import TORCH_VERSION, validate_bundled_dlls, write_runtime_manifest
from backend.release import REPOSITORY, version_key


def freeze(script, output, *options):
    # Never reuse the CPU build's import analysis when building with CUDA.
    # Isolate each spec, work tree and PyInstaller binary cache.
    # Keep generated spec paths on the checkout drive on Windows runners.
    with tempfile.TemporaryDirectory(dir=os.path.abspath('builds')) as tmp:
        subprocess.run([
            sys.executable, '-m', 'PyInstaller', '--noupx', '--onedir',
            '--workpath', os.path.join(tmp, 'work'), '--specpath', tmp,
            '--distpath', os.path.abspath(output), *options, os.path.abspath(script),
        ], check=True, env=dict(os.environ, PYINSTALLER_CONFIG_DIR=os.path.join(tmp, 'cache')))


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
mode = parser.add_mutually_exclusive_group()
mode.add_argument('--installer-payload', action='store_true', help='Build the complete offline installer payload.')
mode.add_argument('--online-payload', action='store_true', help='Build the app-only payload and Setup helper.')
parser.add_argument('--component-catalog', action='store_true', help='Verify both payloads and index pinned components.')
args = parser.parse_args()
installed = args.installer_payload or args.online_payload
if args.component_catalog and not args.installer_payload:
    parser.error('Build the online payload first, then use --installer-payload --component-catalog.')
if installed and args.prune_torchlibs:
    parser.error('--prune-torchlibs is only for the portable build.')
if installed and args.zip:
    parser.error('Build the portable ZIP separately so it never contains an install marker.')
if installed:
    import torch
    import torchvision
    expected_variant = 'cpu' if args.online_payload else 'cu113'
    if (sys.platform != 'win32' or sys.version_info[:2] != (3, 7) or sys.maxsize <= 2 ** 32
            or torch.__version__ != TORCH_VERSION + '+' + expected_variant
            or torch.version.cuda != (None if args.online_payload else '11.3')
            or torchvision.__version__ != '0.11.2+' + expected_variant):
        parser.error('Expected 64-bit Windows Python 3.7 and the pinned {} torch/torchvision wheels.'
                     .format(expected_variant))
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
Path('builds').mkdir(exist_ok=True)
build_dir = 'builds/%s' % build_name
if installed:
    build_dir = str(components.ONLINE if args.online_payload else components.OFFLINE)
if os.path.exists(build_dir):
    parser.error('Build destination already exists: {}'.format(build_dir))
if args.online_payload and components.HELPER.exists():
    parser.error('Component helper destination already exists: {}'.format(components.HELPER))
if args.component_catalog:
    components.check_online_payload(components.ONLINE, components.HELPER)
    if components.CATALOG.exists():
        parser.error('Catalog destination already exists: {}'.format(components.CATALOG))

freeze('main.py', build_dir, '--hidden-import=sklearn.utils._cython_blas',
       '--hidden-import=skimage.io._plugins.tifffile_plugin', '--hidden-import=torchvision',
       '--additional-hooks-dir', os.path.abspath('hooks'))

if sys.platform == 'win32':
    # Self-extracting launchers have been quarantined by Defender on ML-Desk.
    freeze('desktop_main.py', build_dir, '--noconsole', '--name', 'RootDetector',
           '--icon', os.path.abspath('packaging/windows/RootDetector.ico'))
    host_dir = os.path.join(build_dir, 'RootDetector')
    for name in os.listdir(host_dir):
        destination = os.path.join(build_dir, name)
        if os.path.exists(destination):
            raise SystemExit('Desktop host output collides with package file: {}'.format(name))
        shutil.move(os.path.join(host_dir, name), destination)
    os.rmdir(host_dir)

shutil.copytree('static', build_dir+'/static')
models = parse_pretrained_models_file('models/pretrained_models.txt')
copy_release_files('.', build_dir, models, bundle_models=args.installer_payload)
if sys.platform == 'win32':
    copy_windows_notices(build_dir)
if 'linux' in sys.platform:
    os.symlink('/main/main', build_dir+'/main.run')
elif not installed:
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
description = 'full portable ZIP (the legacy partial update ZIP is not published)'
if args.online_payload:
    description = 'online installer with verified models and CPU or CUDA components selected at setup'
elif args.installer_payload:
    description = 'per-user installer with five verified models, bundled PyTorch 1.10.1, CUDA 11.3 and CPU support'
build_info = (
    '{}\n'
    'Version: {}\n'
    'Repository: {}\n'
    'Commit: {}\n'
    'Build UTC: {}\n'
    'GitHub Actions run: {}\n'
    'Package: {}\n'
).format(
    'Root Detector Windows installer' if installed else 'Root Detector portable build',
    release_metadata['version'],
    repository,
    commit,
    datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
    run_url,
    description,
)
open(build_dir+'/BUILD-INFO.txt', 'w').write(build_info)
if installed:
    torch_libs = os.path.join(build_dir, 'main', 'torch', 'lib')
    validate_bundled_dlls(os.path.join(os.path.dirname(torch.__file__), 'lib'), torch_libs)
    excluded = components.trim_build_libraries(build_dir, online=args.online_payload)
    open(os.path.join(build_dir, 'INSTALL-MODE.txt'), 'w').write(
        'Installed Root Detector; per-user data is stored under LOCALAPPDATA.\n'
    )
    if args.online_payload:
        (components.ONLINE / 'ONLINE-MODE.txt').write_text('Components managed by Setup.\n')
        with tempfile.TemporaryDirectory(dir='builds') as tmp:
            freeze('windows_components.py', tmp, '--console', '--name', 'RootDetectorComponents',
                   '--exclude-module', 'torch', '--exclude-module', 'torchvision')
            (Path(tmp) / 'RootDetectorComponents').rename(components.HELPER)
        components.check_online_payload(components.ONLINE, components.HELPER)
    else:
        runtime = write_runtime_manifest(torch_libs, 'cu113')
    components.measure_payload(build_dir, excluded, online=args.online_payload)
    if args.component_catalog:
        components.check_pair(components.ONLINE, components.OFFLINE)
        catalog = components.make_catalog(release_metadata['version'], components.WHEELS, 'models', models)
        components.check_runtime_files(runtime, catalog)
        components.include_cuda_notices(components.ONLINE, components.OFFLINE)
        components.write_json(components.CATALOG, catalog)
elif args.prune_torchlibs:
    print('Removing PyTorch binaries...')
    shutil.rmtree(build_dir+'/main/torch/lib')
elif sys.platform == 'win32':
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
