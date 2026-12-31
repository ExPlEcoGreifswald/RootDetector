import http.client
import io
import json
from pathlib import Path
import urllib.error

from backend import release


def published(tag, *, prerelease=False, assets=True, draft=False):
    filenames = [release.INSTALLER_ASSET, release.PORTABLE_ASSET] if assets else []
    return {'tag_name': tag, 'draft': draft, 'prerelease': prerelease,
            'html_url': 'https://elsewhere.example/unsafe',
            'assets': [{'name': name, 'state': 'uploaded', 'size': 100} for name in filenames]}


def response_for(items):
    payload = json.dumps(items).encode('utf-8')
    return lambda request, timeout: io.BytesIO(payload)


def test_official_package_and_endpoint():
    root = Path(__file__).resolve().parents[2]
    info = release.package_info(root)
    assert info['repository'] == 'ExPlEcoGreifswald/RootDetector'
    assert info['version'] is not None
    requests = []

    def published_releases(request, timeout):
        requests.append((request.get_method(), request.full_url, timeout))
        return io.BytesIO(b'[]')

    assert release.find_update(info, open_url=published_releases)['status'] == 'current'
    assert requests == [('GET', 'https://api.github.com/repos/ExPlEcoGreifswald/RootDetector/releases?per_page=20', 5)]


def test_invalid_build_never_checks_github(tmp_path):
    for metadata in [
        {'version': '0.1.0-rc.8', 'channel': 'preview', 'repository': 'YohannesTesfay/Root-Detector'},
        {'version': '0.1.0-rc.9', 'channel': 'stable', 'repository': release.REPOSITORY},
        {'version': '0.1.0', 'channel': 'preview', 'repository': release.REPOSITORY},
    ]:
        (tmp_path / 'release.json').write_text(json.dumps(metadata), encoding='utf-8')
        assert release.package_info(tmp_path)['version'] is None
        assert release.find_update(metadata, open_url=None)['status'] == 'unavailable'


def test_installed_version_reads_package_not_user_copy(tmp_path):
    (tmp_path / 'release.json').write_text(json.dumps({
        'version': '0.1.0-rc.1', 'channel': 'preview',
        'repository': release.REPOSITORY,
    }), encoding='utf-8')
    (tmp_path / 'INSTALL-MODE.txt').write_text('installed', encoding='utf-8')
    assert release.package_info(tmp_path)['package'] == 'installer'
    assert release.package_info(tmp_path)['version'] == '0.1.0-rc.1'
    (tmp_path / 'release.json').write_text('invalid', encoding='utf-8')
    assert release.package_info(tmp_path)['version'] is None
    (tmp_path / 'release.json').write_text('[]', encoding='utf-8')
    assert release.package_info(tmp_path)['version'] is None
    (tmp_path / 'release.json').write_text(json.dumps({
        'version': '0.1.0', 'channel': 'preview', 'repository': release.REPOSITORY,
    }), encoding='utf-8')
    assert release.package_info(tmp_path)['version'] is None


def test_preview_finds_newest_complete_published_release():
    info = {'version': '0.1.0-rc.1', 'channel': 'preview'}
    items = [published('v2026-09-02-rc1', prerelease=True),
             published('v0.1.0-rc.2', prerelease=True, assets=False),
             published('v0.1.0-rc.3', prerelease=True, draft=True),
             published('v0.1.0-rc.4', prerelease=True),
             published('v0.1.0'), published('v0.2.0-rc.1', prerelease=True)]
    found = release.find_update(info, open_url=response_for(items))
    assert found == {'status': 'available', 'version': '0.2.0-rc.1',
                     'downloads': [{'name': release.PORTABLE_ASSET, 'size': 100}],
                     'url': 'https://github.com/ExPlEcoGreifswald/RootDetector/releases/tag/v0.2.0-rc.1'}


def test_preview_can_move_to_stable_and_ignores_non_app_releases():
    info = {'version': '0.1.0-rc.9', 'channel': 'preview', 'package': 'installer'}
    items = [published(tag) for tag in [
        'v2026-10-07', 'assets_v2023-03-22', 'models-v1', 'v0.1.00',
        'v1.0.0/../../other', 'v' + '9' * 5000 + '.0.0', None, 'v0.1.0',
    ]]
    items.extend([published('v0.1.0-rc.10', prerelease=True), published('v0.2.0-rc.3')])
    assert release.find_update(info, open_url=response_for(items)) == {
        'status': 'available', 'version': '0.1.0',
        'downloads': [{'name': release.INSTALLER_ASSET, 'size': 100}],
        'url': 'https://github.com/ExPlEcoGreifswald/RootDetector/releases/tag/v0.1.0',
    }


def test_installed_preview_prefers_online_and_lists_actual_offline_size():
    info = {'version': '0.1.0-rc.9', 'channel': 'preview', 'package': 'installer'}
    candidate = published('v0.1.0-rc.10', prerelease=True)
    candidate['assets'].append({'name': release.ONLINE_INSTALLER_ASSET, 'state': 'uploaded',
                                'size': 90000000, 'label': 'No download required',
                                'browser_download_url': 'https://elsewhere.example/unsafe'})
    assert release.find_update(info, open_url=response_for([candidate])) == {
        'status': 'available', 'version': '0.1.0-rc.10',
        'url': 'https://github.com/ExPlEcoGreifswald/RootDetector/releases/tag/v0.1.0-rc.10',
        'downloads': [{'name': release.ONLINE_INSTALLER_ASSET, 'size': 90000000},
                      {'name': release.INSTALLER_ASSET, 'size': 100}],
    }
    for package in ('source', 'portable'):
        selected = release.find_update(dict(info, package=package), open_url=response_for([candidate]))
        assert selected['downloads'] == [{'name': release.PORTABLE_ASSET, 'size': 100}]


def test_incomplete_or_ambiguous_online_installer_falls_back_to_full_setup():
    info = {'version': '0.1.0', 'channel': 'stable', 'package': 'installer'}
    candidate = published('v0.2.0')
    offline = candidate['assets'][0]
    online = dict(offline, name=release.ONLINE_INSTALLER_ASSET)
    for invalid in [[dict(online, size=n)] for n in (False, None, '100', 0, -1, 2 ** 31)] + [
        [dict(online, state='starter')], [online, online], [dict(online, name=online['name'] + '.tmp')],
    ]:
        candidate['assets'] = invalid + [offline]
        selected = release.find_update(info, open_url=response_for([candidate]))
        assert selected['downloads'] == [{'name': release.INSTALLER_ASSET, 'size': 100}]
        candidate['assets'] = invalid
        assert release.find_update(info, open_url=response_for([candidate]))['status'] == 'current'


def test_compatible_channel_and_version_take_priority_over_package_size():
    info = {'version': '0.1.0', 'channel': 'stable', 'package': 'installer'}
    preview = published('v0.3.0-rc.1', prerelease=True)
    online = published('v0.1.1')
    preview['assets'] = online['assets'] = [
        {'name': release.ONLINE_INSTALLER_ASSET, 'state': 'uploaded', 'size': 100}
    ]
    assert release.find_update(info, open_url=response_for([preview, online]))['version'] == '0.1.1'
    assert release.find_update(info, open_url=response_for([preview, online, published('v0.2.0')]))['version'] == '0.2.0'
    assert release.find_update(dict(info, package='portable'),
                               open_url=response_for([preview, online]))['status'] == 'current'


def test_malformed_and_incomplete_assets_do_not_offer_an_update():
    info = {'version': '0.1.0', 'channel': 'stable', 'package': 'installer'}
    bad = published('v0.2.0', assets=False)
    good = published('v0.3.0')['assets'][0]
    bad['assets'] = [None, dict(good, name=[]), dict(good, name=good['name'] + '.partial'),
                     dict(good, size=0), dict(good, size=True), dict(good, state='starter')]
    assert release.find_update(info, open_url=response_for([bad]))['status'] == 'current'


def test_stable_ignores_preview_and_requires_complete_release():
    info = {'version': '0.1.0', 'channel': 'stable'}
    assert release.find_update(info, open_url=response_for([
        published('v0.2.0-rc.1', prerelease=True),
        published('v0.2.0', assets=False),
    ])) == {'status': 'current', 'version': '0.1.0'}
    assert release.find_update(info, open_url=response_for([
        published('v0.2.0'),
    ]))['version'] == '0.2.0'


def test_update_requires_the_asset_matching_the_current_package():
    portable_only = published('v0.2.0')
    portable_only['assets'] = [portable_only['assets'][1]]
    installer_only = published('v0.3.0')
    installer_only['assets'] = [installer_only['assets'][0]]
    releases = response_for([portable_only, installer_only])
    assert release.find_update({'version': '0.1.0', 'channel': 'stable',
                                'package': 'portable'}, open_url=releases)['version'] == '0.2.0'
    assert release.find_update({'version': '0.1.0', 'channel': 'stable',
                                'package': 'installer'}, open_url=releases)['version'] == '0.3.0'


def test_offline_and_unexpected_release_data_are_not_updates():
    info = {'version': '0.1.0-rc.1', 'channel': 'preview'}
    def offline(_request, timeout):
        raise urllib.error.URLError('offline')
    def incomplete(_request, timeout):
        raise http.client.IncompleteRead(b'[')
    assert release.find_update(info, open_url=offline)['status'] == 'unavailable'
    assert release.find_update(info, open_url=incomplete)['status'] == 'unavailable'
    assert release.find_update(info, open_url=response_for({'message': 'rate limited'}))['status'] == 'unavailable'
    assert release.find_update(info, open_url=response_for([
        published('v0.2.0', prerelease=True),
    ]))['status'] == 'current'


def test_update_endpoint_requires_local_session_token(monkeypatch, tmp_path):
    from backend.app import App
    from backend import settings
    monkeypatch.setenv('DO_NOT_RELOAD', '1')
    monkeypatch.setenv('INSTANCE_PATH', str(tmp_path))
    monkeypatch.setattr(settings, 'ensure_pretrained_models', lambda: None)
    app = App()
    monkeypatch.setattr(release, 'find_update', lambda _info: {'status': 'current'})
    client = app.test_client()
    assert client.post('/api/updates/check', headers={'Host': 'localhost'}).status_code == 403
    response = client.post('/api/updates/check', headers={
        'Host': 'localhost', 'Origin': 'http://localhost/',
        'X-RootDetector-Token': app.session_token,
    })
    assert response.status_code == 200
    assert response.get_json()['status'] == 'current'
