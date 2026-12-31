import hashlib
import os
from pathlib import Path

import pytest

import backend.settings as settings


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def test_model_fetch_and_validation_use_declared_checksum(tmp_path, monkeypatch):
    source_data = b'verified model package'
    source = tmp_path / 'source.pt.zip'
    source.write_bytes(source_data)
    models = tmp_path / 'models'
    manifest = {
        'detection/model.pt.zip': {
            'url': source.as_uri(),
            'sha256': sha256(source_data),
        }
    }
    monkeypatch.setattr(settings, 'get_models_path', lambda: str(models))
    monkeypatch.setattr(settings, 'parse_pretrained_models_file', lambda: manifest)

    with pytest.raises(RuntimeError, match='missing'):
        settings.validate_pretrained_models()

    settings.ensure_pretrained_models()
    destination = models / 'detection' / 'model.pt.zip'
    assert destination.read_bytes() == source_data
    assert not os.path.exists(str(destination) + '.download')
    settings.validate_pretrained_models()

    destination.write_bytes(b'corrupt')
    with pytest.raises(RuntimeError, match='checksum mismatch'):
        settings.validate_pretrained_models()
    settings.ensure_pretrained_models()
    assert destination.read_bytes() == source_data
    assert [p.read_bytes() for p in destination.parent.glob('*.unverified')] == [b'corrupt']
    settings.validate_pretrained_models()


def test_official_manifest_is_pinned_across_windows_and_unix(tmp_path):
    original = Path(settings.DEFAULT_PRETRAINED_FILE).read_text(encoding='utf-8')
    manifest = tmp_path / 'pretrained_models.txt'
    manifest.write_bytes(original.replace('\n', '\r\n').encode())
    models = settings.parse_pretrained_models_file(manifest)
    assert len(models) == 5
    for path, model in models.items():
        assert model['url'] == settings.MODEL_RELEASE + Path(path).name
        assert len(model['sha256']) == 64
    manifest.write_text(original.replace('tracking/', 'other/'))
    with pytest.raises(RuntimeError, match='manifest checksum mismatch'):
        settings.parse_pretrained_models_file(manifest)


@pytest.fixture
def offline_model(tmp_path, monkeypatch):
    package = tmp_path / 'installation'
    models = tmp_path / 'data' / 'models'
    models.parent.mkdir()
    path = 'detection/reference.pt.zip'
    bundled = package / 'models' / path
    bundled.parent.mkdir(parents=True)
    bundled.write_bytes(b'original')
    manifest = {path: {'url': 'https://unused.invalid', 'sha256': sha256(b'original')}}
    monkeypatch.setattr(settings, 'parse_pretrained_models_file', lambda: manifest)
    monkeypatch.setattr(settings, 'get_models_path', lambda: str(models))
    monkeypatch.setattr(settings, 'path_to_main_module', lambda: str(package))
    monkeypatch.setenv('ROOTDETECTOR_INSTALLED', '1')
    monkeypatch.setattr(settings.urllib.request, 'urlopen', lambda *args, **kw: pytest.fail('network used'))
    return bundled, models / path


def test_installed_first_start_and_local_repair(offline_model):
    bundled, destination = offline_model
    custom = destination.with_name('my-custom.pt.zip')
    custom.parent.mkdir(parents=True)
    custom.write_bytes(b'never overwrite')
    settings.ensure_pretrained_models()
    assert destination.read_bytes() == b'original'
    assert not list(destination.parent.glob('*.unverified'))
    destination.write_bytes(b'truncated')
    settings.ensure_pretrained_models()
    assert destination.read_bytes() == b'original'
    assert custom.read_bytes() == b'never overwrite'
    bundled.unlink()
    settings.ensure_pretrained_models()  # A valid existing copy needs no repair.
    assert [p.read_bytes() for p in destination.parent.glob('*.unverified')] == [b'truncated']
    settings.validate_pretrained_models()


def test_offline_repair_preserves_prior_weights_on_backup_failure(offline_model, monkeypatch):
    _, destination = offline_model
    destination.parent.mkdir(parents=True)
    destination.write_bytes(b'local trained weights')

    def no_space(*args):
        raise OSError('Disk full')

    monkeypatch.setattr(settings.shutil, 'copyfileobj', no_space)
    with pytest.raises(RuntimeError, match='Disk full'):
        settings.ensure_pretrained_models()
    assert destination.read_bytes() == b'local trained weights'
    assert list(destination.parent.iterdir()) == [destination]


@pytest.mark.parametrize('bad_source', ['missing', 'changed', 'oversized'])
def test_failed_repair_keeps_previous_file(offline_model, monkeypatch, bad_source):
    bundled, destination = offline_model
    destination.parent.mkdir(parents=True)
    destination.write_bytes(b'previous')
    if bad_source == 'missing':
        bundled.unlink()
    elif bad_source == 'changed':
        bundled.write_bytes(b'invalid')
    else:
        monkeypatch.setattr(settings, 'MAX_MODEL_BYTES', 4)
    with pytest.raises(RuntimeError, match='reinstall Root Detector'):
        settings.ensure_pretrained_models()
    assert destination.read_bytes() == b'previous'
    assert not list(destination.parent.glob('*.download'))
    assert not list(destination.parent.glob('*.unverified'))


@pytest.mark.parametrize('linked', ['models', 'detection', 'reference.pt.zip'])
def test_offline_repair_rejects_redirected_paths(offline_model, tmp_path, linked):
    _, destination = offline_model
    link = next(p for p in (destination, *destination.parents) if p.name == linked)
    link.parent.mkdir(parents=True, exist_ok=True)
    target = tmp_path / 'other'
    if link == destination:
        target.write_bytes(b'other')
    else:
        target.mkdir()
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        pytest.skip('Creating symbolic links is unavailable')
    with pytest.raises((settings.ValidationError, RuntimeError)):
        settings.ensure_pretrained_models()
    if target.is_dir():
        assert not list(target.iterdir())
    else:
        assert target.read_bytes() == b'other'
