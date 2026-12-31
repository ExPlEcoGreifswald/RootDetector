import hashlib
import io
import json
import os
from pathlib import Path

import pytest

from backend import cli, model_trust, root_detection, settings, training
from backend.app import App
from backend.security import ValidationError, sha256


class Model:
    def __init__(self, value):
        self.value = value

    def save(self, path):
        path.write_bytes(b'new weights')


@pytest.fixture
def store(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[2]
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('ROOT_PATH', str(root))
    monkeypatch.setenv('INSTANCE_PATH', str(tmp_path))
    monkeypatch.setenv('DO_NOT_RELOAD', '1')
    monkeypatch.setattr(settings, 'ensure_pretrained_models', lambda: None)
    monkeypatch.setattr(settings, 'get_device_status', lambda **kw: {'available_gpu': None})
    manifest = {}
    for kind in model_trust.KINDS:
        relative = kind + '/official.pt.zip'
        path = tmp_path / 'models' / relative
        path.parent.mkdir(parents=True)
        path.write_bytes(kind.encode())
        manifest[relative] = {'sha256': sha256(path)}
    monkeypatch.setattr(settings, 'parse_pretrained_models_file', lambda: manifest)

    class Importer:
        def __init__(self, source):
            assert isinstance(source, io.BytesIO)
            self.value = source.read()

        def load_pickle(self, *args, **kwargs):
            return Model(self.value)

    monkeypatch.setattr(model_trust.torch.package, 'PackageImporter', Importer)
    return tmp_path / 'models' / 'detection'


def headers(app):
    return {'Host': 'localhost', 'Origin': 'http://localhost', 'X-RootDetector-Token': app.session_token}


def test_untrusted_files_are_never_imported_or_inspected(store, monkeypatch):
    for suffix in model_trust.SUFFIXES:
        (store / ('extra' + suffix)).write_bytes(b'unknown')
    (store / 'unsafe&name.pt.zip').write_bytes(b'not a portable name')
    (store / 'trusted-models.json').write_text('{}')
    monkeypatch.setattr(model_trust.torch.package, 'PackageImporter', lambda *_: pytest.fail('unexpected import'))
    monkeypatch.setattr(model_trust.pickle, 'loads', lambda *_: pytest.fail('unexpected unpickle'))
    available, pending = model_trust.inventory(with_properties=True)
    assert [m['name'] for m in available['detection']] == ['official']
    assert [m['filename'] for m in pending] == ['extra.pt.zip']
    for suffix in model_trust.SUFFIXES:
        with pytest.raises(ValidationError):
            settings.Settings.load_modelfile(store / ('extra' + suffix))


def test_review_requires_session_confirmation_and_exact_current_digest(store):
    path = store / 'old.pt.zip'
    path.write_bytes(b'original')
    Path('settings.json').write_text(json.dumps({'active_models': {'detection': 'old'}}))
    app = App()
    client = app.test_client()
    auth = headers(app)
    data = client.get('/settings').get_json()
    assert data['blocked_models'] == {'detection': 'old'}
    assert data['settings']['active_models']['detection'] == 'old'
    assert 'detection' not in app.settings.models
    assert client.post('/api/pipeline/runs', json={}, headers=auth).status_code == 409
    candidate = data['pending_models'][0]
    endpoint = '/api/models/trust'
    assert client.post(endpoint, json=candidate, headers=auth).status_code == 400
    candidate['trust'] = True
    assert client.post(endpoint, json=candidate).status_code == 403
    path.write_bytes(b'changed')
    assert client.post(endpoint, json=candidate, headers=auth).status_code == 409
    candidate['sha256'] = sha256(path)
    assert client.post(endpoint, json=candidate, headers=auth).status_code == 200
    assert 'detection' not in app.settings.models  # Approval does not load a model.
    assert client.post('/settings', json=data['settings'], headers=auth).status_code == 200
    assert app.settings.models['detection'].value == b'changed'
    assert not app.settings.blocked_models
    assert settings.Settings().models['detection'].value == b'changed'
    path.write_bytes(b'replacement')
    assert root_detection._model_identity(app.settings)['sha256'] == candidate['sha256']
    assert settings.Settings().blocked_models == {'detection': 'old'}
    candidate['sha256'] = sha256(path)
    assert client.post(endpoint, json=candidate, headers=auth).status_code == 200
    assert client.post('/settings', json=data['settings'], headers=auth).status_code == 200
    assert app.settings.models['detection'].value == b'replacement'
    assert root_detection._model_identity(app.settings)['sha256'] == candidate['sha256']


def test_approval_is_filename_and_kind_bound_without_link_or_official_override(store):
    path = store / 'custom.pt.zip'
    path.write_bytes(b'approved')
    model_trust.approve('detection', path.name, sha256(path))
    for other in [store / 'other.pt.zip', store.parent / 'tracking' / path.name]:
        other.write_bytes(path.read_bytes())
        with pytest.raises(ValidationError):
            settings.Settings.load_modelfile(other)
    for filename in ['../custom.pt.zip', 'official.pt.zip', 'official.pkl', 'custom.zip', 'a:stream.pt']:
        with pytest.raises(ValidationError):
            model_trust.approve('detection', filename, sha256(path))
    official = store / 'official.pt.zip'
    official.write_bytes(b'changed')
    with pytest.raises(ValidationError):
        settings.Settings.load_modelfile(official, explicit_digest=sha256(official))


def test_linked_model_cannot_be_approved(store):
    path = store / 'source.pt.zip'
    path.write_bytes(b'original')
    try:
        (store / 'link.pt.zip').symlink_to(path)
    except OSError as error:
        if getattr(error, 'winerror', None) != 1314:
            raise
        pytest.skip('Creating symbolic links is not permitted by this Windows account.')
    with pytest.raises(ValidationError):
        model_trust.approve('detection', 'link.pt.zip', sha256(path))


def test_training_only_registers_fresh_output_and_preserves_existing_models(store):
    app = App()
    client = app.test_client()
    payload = {'newname': 'trained', 'options': {'training_type': 'detection'}}
    auth = headers(app)
    assert client.post('/save_model', json=payload, headers=auth).status_code == 409
    assert not Path('trusted-models.json').exists()
    app.training_results['detection'] = training.TrainingResult('completed')
    assert client.post('/save_model', json=payload, headers=auth).status_code == 200
    path = store / 'trained.pt.zip'
    assert settings.Settings().load_model('detection', 'trained').value == b'new weights'
    assert root_detection._model_identity(app.settings)['sha256'] == sha256(path)
    path.write_bytes(b'original custom file')
    assert client.post('/save_model', json=payload, headers=auth).status_code == 409
    assert path.read_bytes() == b'original custom file'
    with pytest.raises(ValidationError):
        settings.Settings.load_modelfile(path)
    payload['newname'] = 'official'
    assert client.post('/save_model', json=payload, headers=auth).status_code == 400
    assert (store / 'official.pt.zip').read_bytes() == b'detection'


def test_only_current_completed_training_can_register_a_model(store, monkeypatch):
    app = App()
    client = app.test_client()
    auth = headers(app)
    app.training_results['detection'] = training.TrainingResult('completed')
    with monkeypatch.context() as patch:
        patch.setattr(app.training_manager, 'active_run', lambda: object())
        assert client.post('/save_model', json={'newname': 'during'}, headers=auth).status_code == 409
        assert client.post('/settings', json={'use_gpu': True}, headers=auth).status_code == 409
    alternate = store / 'alternate.pt.zip'
    alternate.write_bytes(b'other model')
    model_trust.approve('detection', alternate.name, sha256(alternate))
    changed = {'active_models': {'detection': 'alternate'}}
    assert client.post('/settings', json=changed, headers=auth).status_code == 200
    assert client.post('/save_model', json={'newname': 'after'}, headers=auth).status_code == 409
    assert not (store / 'during.pt.zip').exists()
    assert not (store / 'after.pt.zip').exists()


def test_external_cli_files_need_explicit_digest_unless_official(store, monkeypatch):
    monkeypatch.setenv('ROOTDETECTOR_INSTALLED', '1')
    calls = []
    monkeypatch.setattr(settings, 'ensure_pretrained_models', lambda: calls.append('provisioned'))
    current = cli._settings()
    assert calls == ['provisioned']
    external = Path('elsewhere.pt.zip')
    external.write_bytes((store / 'official.pt.zip').read_bytes())
    assert cli._select_model(current, 'detection', external, None).value == b'detection'
    external.write_bytes(b'external')
    with pytest.raises(ValidationError):
        cli._select_model(current, 'detection', external, None)
    with pytest.raises(ValidationError):
        cli._select_model(current, 'detection', external, '0' * 64)
    cli._select_model(current, 'detection', external, sha256(external))
    assert root_detection._model_identity(current) == {
        'name': 'elsewhere', 'size': 8, 'sha256': hashlib.sha256(b'external').hexdigest(),
    }
    assert not os.path.exists('trusted-models.json')
