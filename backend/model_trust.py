"""Root Detector model packages contain executable Python, not just weights.

Only the shipped manifest or an explicit approval in the current instance may
authorize loading. Never discover approvals from inside an imported folder.
"""

import hashlib
import io
import json
import os
from pathlib import Path
import pickle
import tempfile
import threading
import weakref
import zipfile

import torch

from base.backend.paths import get_instance_path, get_models_path
from backend.security import ValidationError, safe_resolve, sha256, validate_filename


KINDS = ('detection', 'exclusion_mask', 'tracking')
SUFFIXES = ('.pt.zip', '.pt', '.pkl')
_lock = threading.Lock()
# Cache provenance must refer to the in-memory weights, not a replacement on
# disk. Do not write these bookkeeping fields into serialized PyTorch objects.
_identities = weakref.WeakKeyDictionary()


def identity(model):
    try:
        return _identities.get(model)
    except TypeError:  # Callers may provide a non-module test double.
        return None


def _official():
    from backend.settings import parse_pretrained_models_file
    return {name: info['sha256'] for name, info in parse_pretrained_models_file().items()}


def _registry():
    return _regular_child(Path(get_instance_path()).resolve(), 'trusted-models.json')


def _approvals():
    try:
        approvals = json.loads(_registry().read_text(encoding='utf-8'))
        if isinstance(approvals, dict):
            return approvals
    except (OSError, ValueError):
        pass
    return {}


def _record(key, digest):
    with _lock:
        approvals = _approvals()
        approvals[key] = digest
        path = _registry()
        with tempfile.NamedTemporaryFile(mode='w', dir=str(path.parent), delete=False) as out:
            temp = out.name
            json.dump(approvals, out, sort_keys=True, indent=2)
        try:
            os.replace(temp, str(path))
        finally:
            if os.path.exists(temp):
                os.unlink(temp)


def model_name(filename):
    validate_filename(filename)
    suffix = next((ext for ext in SUFFIXES if filename.endswith(ext)), None)
    # Fomantic dropdown values are rendered as HTML attributes and text.
    if not suffix or filename.startswith('.') or any(c in filename for c in "<>\"&':"):
        raise ValidationError('Unsupported model filename.', 'invalid_model_name')
    return validate_filename(filename[:-len(suffix)])


def _regular_child(parent, name):
    # Reject aliases even to other paths inside the directory: approvals are
    # specific to a model type, filename and digest, not a symlink target.
    path = parent / name
    if Path(safe_resolve(str(parent), name)) != path:
        raise ValidationError('Linked model files or folders are not supported.', 'unsafe_path')
    return path


def _folder(kind):
    if kind not in KINDS:
        raise ValidationError('Unknown model type.', 'invalid_model_type')
    root = _regular_child(Path(get_instance_path()).resolve(), 'models')
    return _regular_child(root, kind)


def _check_custom(kind, filename):
    key = kind + '/' + model_name(filename)
    reserved = {entry.casefold() for entry in _official()}
    if any((key + ext).casefold() in reserved for ext in SUFFIXES):
        raise ValidationError('Choose a name distinct from the supplied models.', 'reserved_model')


def approve(kind, filename, digest):
    """Recheck the file the operator reviewed, without opening it as a model."""
    folder = _folder(kind)
    _check_custom(kind, filename)
    path = _regular_child(folder, filename)
    if not path.is_file() or sha256(str(path)) != digest:
        raise ValidationError('Model file changed. Reopen Settings and review it again.', 'model_changed', 409)
    _record(kind + '/' + filename, digest)
    return model_name(filename)


def training_destination(kind, filename):
    _check_custom(kind, filename)
    Path(get_models_path()).mkdir(exist_ok=True)
    folder = _folder(kind)
    folder.mkdir(exist_ok=True)
    return _regular_child(folder, filename)


def save_trained(kind, staged, target, model):
    """Publish only a newly trained file, never silently overwrite an old model."""
    digest = sha256(staged)
    with _lock:
        if any((target.parent / (model_name(target.name) + ext)).exists() for ext in SUFFIXES):
            raise ValidationError('A model with that name exists. Choose another name.', 'model_exists', 409)
        os.replace(staged, str(target))
    _record(kind + '/' + target.name, digest)
    _identities[model] = {'sha256': digest, 'size': target.stat().st_size}


def properties(path):
    """Inspect plain metadata without importing any Python from the package."""
    if path.suffix == '.pkl':
        return None
    try:
        with zipfile.ZipFile(str(path)) as archive:
            for entry in archive.infolist():
                if entry.filename.endswith('/model/class_list.txt') and entry.file_size <= 65536:
                    classes = archive.read(entry).decode('utf-8').splitlines()
                    return {'known_classes': [c for c in classes if c.lower() not in ('', 'other')
                                              and not any(ch in c for ch in '<>&')]}
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile):
        pass
    return None


def inventory(with_properties=False):
    """The first extension wins, like the original selector and cache identity."""
    official = _official()
    approvals = _approvals()
    available = {}
    pending = []
    for kind in KINDS:
        available[kind] = []
        if not (Path(get_models_path()) / kind).is_dir():
            continue
        folder = _folder(kind)
        candidates = {}
        for path in folder.iterdir():
            try:
                stem = model_name(path.name)
                if not _regular_child(folder, path.name).is_file():
                    continue
            except ValidationError:
                continue
            previous = candidates.get(stem)
            if previous is None or SUFFIXES.index(path.name[len(stem):]) < SUFFIXES.index(previous.name[len(stem):]):
                candidates[stem] = path
        # A custom model should never become the default simply by sorting first.
        for name, path in sorted(candidates.items(), key=lambda pair: (
                kind + '/' + pair[1].name not in official, pair[0])):
            key = kind + '/' + path.name
            expected = official.get(key, approvals.get(key))
            if not with_properties and not expected:
                continue
            try:
                digest = sha256(str(path))
            except OSError:
                continue
            if expected == digest:
                available[kind].append({'name': name, 'properties': properties(path)}
                                       if with_properties else name)
            elif key not in official:
                pending.append({'kind': kind, 'filename': path.name, 'sha256': digest})
    return available, pending


def load(path, explicit_digest=None):
    """Deserialize exactly the verified bytes, never reopen a verified path."""
    path = Path(path).absolute()
    model_name(path.name)
    expected = explicit_digest
    official = _official()
    if explicit_digest is not None:
        expected = explicit_digest = explicit_digest.lower()
    local = path.parent.parent.resolve() == Path(get_models_path()).resolve()
    if local:
        kind = path.parent.name
        path = _regular_child(_folder(kind), path.name)
        key = kind + '/' + path.name
        expected = official.get(key, explicit_digest or _approvals().get(key))
        if explicit_digest is not None and explicit_digest != expected:
            raise ValidationError('Expected digest does not match the official model.', 'model_not_trusted')
    if local and not expected:
        raise ValidationError('Unknown model. Review it in Settings before use.', 'model_not_trusted')
    if not path.is_file():
        raise ValidationError('Model file not found. Choose a model in Settings.', 'missing_model')
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    # Existing CLI workflows can pass a separate copy of a released package.
    if digest != expected and not (not local and expected is None and digest in official.values()
                                   and path.name.endswith('.pt.zip')):
        raise ValidationError('Model not trusted or changed. Review it in Settings or supply its trusted '
                              'SHA-256 on the command line.', 'model_not_trusted')
    try:
        if path.suffix == '.pkl':
            model = pickle.loads(data)
        else:
            importer = torch.package.PackageImporter(io.BytesIO(data))
            model = importer.load_pickle('model', 'model.pkl', map_location='cpu')
        _identities[model] = {'sha256': digest, 'size': len(data)}
        return model
    except Exception as exc:
        raise ValidationError('Model could not be opened. Select another model in Settings.', 'invalid_model') from exc


def load_selected(kind, name):
    validate_filename(name)
    folder = _folder(kind)
    for suffix in SUFFIXES:
        path = _regular_child(folder, name + suffix)
        if path.is_file():
            return load(path)
    raise ValidationError('Model missing. Review the selected model in Settings.', 'missing_model')
