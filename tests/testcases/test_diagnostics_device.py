from types import SimpleNamespace

import torch

from backend.diagnostics import _torch_details


def test_diagnostics_honor_cpu_selection_on_gpu_machine(monkeypatch):
    monkeypatch.setattr(torch.cuda, 'is_available', lambda: True)
    monkeypatch.setattr(torch.cuda, 'device_count', lambda: 0)
    details = _torch_details(SimpleNamespace(use_gpu=False))
    assert details['cuda_available'] is True
    assert details['requested_device'] == 'cpu'
    assert details['effective_inference_device'] == 'cpu'


def test_diagnostics_do_not_imply_fallback_for_unavailable_gpu(monkeypatch):
    monkeypatch.setattr(torch.cuda, 'is_available', lambda: False)
    details = _torch_details(SimpleNamespace(use_gpu=True))
    assert details['requested_device'] == 'cuda'
    assert details['effective_inference_device'] is None
    assert _torch_details()['effective_inference_device'] is None
    assert 'runtime_note' not in details


def test_diagnostics_explain_separate_cuda_libraries_without_assuming_portable(monkeypatch):
    monkeypatch.setattr(torch.cuda, 'is_available', lambda: True)
    monkeypatch.setattr(torch.cuda, 'device_count', lambda: 0)
    monkeypatch.setattr(torch.version, 'cuda', None)
    details = _torch_details(SimpleNamespace(use_gpu=True))
    assert details['effective_inference_device'] == 'cuda'
    assert details['cuda_version'] is None
    assert 'CPU build label' in details['runtime_note']
    assert 'portable' not in details['runtime_note'].lower()
    assert 'first launch' not in details['runtime_note'].lower()

    monkeypatch.setattr(torch.version, 'cuda', '11.3')
    assert 'runtime_note' not in _torch_details()
