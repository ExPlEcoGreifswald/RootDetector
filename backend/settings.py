import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import typing as tp
import urllib.request

from base.backend.app import get_models_path, path_to_main_module
from base.backend.settings import Settings as BaseSettings
from backend.device import get_device_status
from backend import model_trust
from backend.security import ValidationError


class Settings(BaseSettings):
    exmask_enabled: bool
    tracking_exclusion_policy: str
    tracking_sampling_mode: str
    use_gpu: bool
    too_many_roots: int

    @classmethod
    def get_available_models(cls, with_properties=False):
        return model_trust.inventory(with_properties)[0]

    load_model = staticmethod(model_trust.load_selected)
    load_modelfile = staticmethod(model_trust.load)
    get_model_properties = staticmethod(model_trust.properties)

    @classmethod
    def get_defaults(cls):
        defaults = tp.cast(tp.Dict[str, tp.Any], super().get_defaults())
        defaults['exmask_enabled'] = False
        defaults['tracking_exclusion_policy'] = 'first'
        defaults['tracking_sampling_mode'] = 'legacy'
        defaults['use_gpu']        = False
        defaults['too_many_roots'] = 100000
        return defaults

    def load_settings_from_file(self):
        settings = self.get_defaults()
        if os.path.isfile(self.FILENAME):
            with open(self.FILENAME, encoding='utf-8') as source:
                saved = json.load(source)
            # Only restore known fields. In particular, never accept model
            # approvals or loaded objects as part of a settings file.
            for key in settings:
                if key == 'active_models':
                    active = saved.get(key, {})
                    if isinstance(active, dict):
                        settings[key].update({k: active[k] for k in settings[key] if k in active})
                elif key in saved:
                    settings[key] = saved[key]
        return settings

    def set_settings(self, s, save=True):
        # Stage all loads before changing the current selection. An older
        # installation may reference an unapproved or missing model; retain
        # that choice and require review instead of substituting a default.
        models = dict(self.models)
        blocked = {}
        selected = s['active_models']
        for kind, name in selected.items():
            if (self.active_models.get(kind) == name and kind in models
                    and kind not in getattr(self, 'blocked_models', {})):
                continue
            if name is None and not save:
                continue
            try:
                models[kind] = self.load_model(kind, name)
            except ValidationError:
                if save:
                    raise
                blocked[kind] = name
        if save:
            persisted = dict(selected)
            if '' in selected.values():
                previous = self.load_settings_from_file()['active_models']
                for kind, name in selected.items():
                    if name == '':  # Keep the last saved selection for an in-memory training run.
                        persisted[kind] = previous.get(kind)
            with open(self.FILENAME, 'w', encoding='utf-8') as output:
                json.dump(dict(s, active_models=persisted), output, indent=2)
        self.models = models
        self.blocked_models = blocked
        self.__dict__.update(dict(s, active_models=dict(selected)))

    def get_settings_as_dict(self):
        models, pending = model_trust.inventory(with_properties=True)
        s = {
            'settings': {key: getattr(self, key) for key in (
                'active_models', 'exmask_enabled', 'tracking_exclusion_policy',
                'tracking_sampling_mode', 'use_gpu', 'too_many_roots',
            )},
            'available_models': models,
            'pending_models': pending,
            'blocked_models': self.blocked_models,
        }
        s['device_status'] = get_device_status(use_gpu=bool(getattr(self, 'use_gpu', False)))
        s['available_gpu'] = s['device_status']['available_gpu']
        return s


# Always read the distribution manifest, never a copy in the writable model
# directory. Pin its LF-normalized bytes independently of downloaded packages.
DEFAULT_PRETRAINED_FILE = os.path.join(path_to_main_module(), 'models', 'pretrained_models.txt')
MANIFEST_SHA256 = 'c9debfd1e065ba1322f486b50b9371c4549f28b63c9feeaff5283248633e89d8'
MODEL_RELEASE = 'https://github.com/ExPlEcoGreifswald/RootDetector/releases/download/models-v1/'
MAX_MODEL_BYTES = 128 * 1024 * 1024


def parse_pretrained_models_file(path=DEFAULT_PRETRAINED_FILE) -> dict:
    with open(path, encoding='utf-8') as source:
        content = source.read()
    if hashlib.sha256(content.encode('utf-8')).hexdigest() != MANIFEST_SHA256:
        raise RuntimeError('Model manifest checksum mismatch. Restore the original Root Detector package.')
    models = {}
    for lineno, line in enumerate(content.splitlines(), 1):
        destination, url, digest = (field.strip() for field in line.split(' : '))
        if (not re.fullmatch(r'(detection|exclusion_mask|tracking)/[A-Za-z0-9_-][A-Za-z0-9_.-]*\.pt\.zip', destination)
                or url != MODEL_RELEASE + destination.split('/')[1]
                or not re.fullmatch('[a-f0-9]{64}', digest) or destination in models):
            raise ValueError('Invalid pretrained model entry on line {}'.format(lineno))
        models[destination] = {'url': url, 'sha256': digest}
    return models


def _sha256(path:str) -> str:
    digest = hashlib.sha256()
    with open(path, 'rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def validate_pretrained_models() -> None:
    """Fail without network access when required model files are missing or corrupt."""
    models_path = get_models_path()
    problems = []
    for relative_path, model in parse_pretrained_models_file().items():
        destination = os.path.join(models_path, relative_path)
        if not os.path.isfile(destination):
            problems.append('missing {}'.format(relative_path))
            continue
        expected_hash = model['sha256']
        if expected_hash and _sha256(destination) != expected_hash:
            problems.append('checksum mismatch {}'.format(relative_path))
    if problems:
        raise RuntimeError(
            'Pretrained models are not ready ({}). Run `python fetch_pretrained_models.py` '
            'or `docker compose -f compose.core.yml run --rm model-fetch`.'.format('; '.join(problems))
        )


def _preserve_replaced_model(destination):
    """Older versions could save trained weights under a reference filename."""
    backup = tempfile.NamedTemporaryFile(
        dir=os.path.dirname(destination), prefix=os.path.basename(destination) + '.',
        suffix='.unverified', delete=False)
    try:
        with backup, open(destination, 'rb') as previous:
            shutil.copyfileobj(previous, backup)
            backup.flush()
            os.fsync(backup.fileno())
    except OSError:
        os.unlink(backup.name)
        raise


def _install_verified_model(source, destination, expected_hash):
    """Stream to a unique file alongside the target; never expose partial data."""
    folder = os.path.dirname(destination)
    digest = hashlib.sha256()
    staged = tempfile.NamedTemporaryFile(dir=folder, suffix='.download', delete=False)
    try:
        with staged as output:
            for block in iter(lambda: source.read(1024 * 1024), b''):
                if output.tell() + len(block) > MAX_MODEL_BYTES:
                    raise RuntimeError('Model package exceeds the size limit.')
                digest.update(block)
                output.write(block)
        if digest.hexdigest() != expected_hash:
            raise RuntimeError('Model checksum mismatch for {}.'.format(os.path.basename(destination)))
        # A damaged download and a user's own model cannot be distinguished
        # by a failed checksum. Keep both out of model discovery and packaging.
        if os.path.isfile(destination):
            _preserve_replaced_model(destination)
        os.replace(staged.name, destination)
    finally:
        if os.path.exists(staged.name):
            os.remove(staged.name)


def ensure_pretrained_models() -> None:
    """Provision official models only. Installed builds never fetch missing files."""
    from backend.security import safe_resolve

    def checked_child(parent, name):
        child = parent / name
        if Path(safe_resolve(str(parent), name)) != child:
            raise RuntimeError('Unexpected linked model path: {}'.format(child))
        return child

    root = Path(get_models_path())
    models_path = checked_child(root.parent.resolve(strict=True), root.name)
    models_path.mkdir(exist_ok=True)
    installed = os.environ.get('ROOTDETECTOR_INSTALLED') == '1'
    for relative_path, model in parse_pretrained_models_file().items():
        kind, filename = relative_path.split('/')
        folder = checked_child(models_path, kind)
        folder.mkdir(exist_ok=True)
        destination = checked_child(folder, filename)
        expected_hash = model['sha256']
        if os.path.isfile(destination) and _sha256(destination) == expected_hash:
            continue
        if installed:
            bundled = os.path.join(path_to_main_module(), 'models', relative_path)
            try:
                with open(bundled, 'rb') as source:
                    _install_verified_model(source, destination, expected_hash)
            except (OSError, RuntimeError) as exc:
                raise RuntimeError(
                    'Could not restore bundled model {}. Check disk space and reinstall '
                    'Root Detector from the official installer. {}'.format(relative_path, exc)
                ) from exc
        else:
            print('Downloading {} ...'.format(relative_path))
            try:
                with urllib.request.urlopen(model['url'], timeout=60) as source:
                    _install_verified_model(source, destination, expected_hash)
            except OSError as exc:
                raise RuntimeError(
                    'Could not install model {}. Check the internet connection '
                    'and available disk space, then retry.'.format(relative_path)
                ) from exc
