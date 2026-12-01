from io import BytesIO
from zipfile import ZipFile, ZipInfo
import stat
import pytest
from fastapi.testclient import TestClient
from portal.api import create_app
from portal.packages import inspect_archive, generate_package
from portal.store import MemoryStore


def archive(entries=None):
    out = BytesIO()
    with ZipFile(out, 'w') as z:
        for name, content in (entries or {'agent/nested/agent.py': 'raise RuntimeError("never execute")\nclass Supervisor: pass\n', 'configs/prompts.json': '{}'}).items():
            z.writestr(name, content)
    return out.getvalue()


def definition():
    return {'name': 'support', 'inference': {'target_module': 'nested.agent', 'target_class': 'Supervisor', 'target_protocol': 'responses'},
            'guardrails': {'enabled': True, 'policies': [{'name': 'pii', 'type': 'pii', 'phases': ['output'], 'response_evaluation': 'streaming'}]},
            'evaluation_judge': 'judge', 'scorers': [{'name': 'quality', 'type': 'rubric', 'criteria': 'Correctness', 'rubric': '- 1: Poor\n- 5: Complete', 'threshold': 4, 'weight': 1}],
            'datasets': {'golden': [{'request': 'Hello', 'expected_response': 'Hello'}]}}


def test_roundtrip_no_execution():
    package, config, report = generate_package(archive(), definition())
    files, targets = inspect_archive(package)
    assert config['inference']['target_module'] == 'nested.agent'
    assert report['output_evaluation'] == 'incremental'
    assert 'scorers/domain/quality.yaml' in files
    assert 'fixtures/golden_dataset.json' in files
    assert 'agentops-manifest.json' in files
    assert targets == [{'module': 'nested.agent', 'class': 'Supervisor'}]


@pytest.mark.parametrize('path', ['../escape.py', '/absolute.py', 'agent/../../oops', 'agent\\oops.py'])
def test_unsafe_zip(path):
    with pytest.raises(ValueError):
        inspect_archive(archive({path: 'x'}))


def test_symlink():
    info = ZipInfo('agent/link.py'); info.external_attr = (stat.S_IFLNK | 0o777) << 16
    with pytest.raises(ValueError):
        inspect_archive(archive({info: '/tmp/x'}))


def test_target_and_guardrail_validation():
    d = definition(); d['inference']['target_class'] = 'Missing'
    with pytest.raises(ValueError, match='class is missing'):
        generate_package(archive(), d)
    d = definition(); d['guardrails']['policies'] = [{'name': 'custom', 'type': 'custom', 'model': 'judge'}]
    with pytest.raises(ValueError, match='prompt'):
        generate_package(archive(), d)


def test_api_roundtrip_and_owner(monkeypatch):
    monkeypatch.delenv('PORTAL_LOCAL_MODE', raising=False)
    store = MemoryStore()
    with TestClient(create_app(store)) as client:
        assert client.get('/api/catalog').status_code == 401
        headers = {'x-forwarded-user': 'owner'}
        r = client.post('/api/drafts', content=archive(), headers=headers)
        assert r.status_code == 200, r.text
        key = r.json()['id']
        assert client.get(f'/api/drafts/{key}', headers={'x-forwarded-user': 'other'}).status_code == 404
        payload = {'definition': definition(), 'expected_version': 0}
        assert client.post(f'/api/drafts/{key}/validate', json=payload, headers=headers).status_code == 200
        assert client.post(f'/api/drafts/{key}/revisions', json=payload, headers=headers).json() == {'version': 1}
        assert client.post(f'/api/drafts/{key}/revisions', json=payload, headers=headers).status_code == 422
        assert client.get(f'/api/drafts/{key}/package', headers=headers).status_code == 200
        assert client.post('/api/drafts', content=archive(), headers={**headers, 'origin': 'https://other.example'}).status_code == 403


def test_revision_immutable():
    s = MemoryStore(); key = s.create('owner', archive()); d = definition()
    s.save('owner', key, d, 0); d['name'] = 'changed'
    assert s.get('owner', key)['revisions'][0]['name'] == 'support'


def test_rubric_and_fixture_rejections():
    d = definition(); d['scorers'][0]['threshold'] = 6
    with pytest.raises(ValueError, match='threshold'):
        generate_package(archive(), d)
    d = definition(); d['datasets']['golden'] = [{}]
    with pytest.raises(ValueError, match='fixture'):
        generate_package(archive(), d)


@pytest.mark.parametrize('field,value', [('inference', []), ('guardrails', []), ('scorers', {}), ('datasets', [])])
def test_malformed_definition(field, value):
    d = definition(); d[field] = value
    with pytest.raises(ValueError):
        generate_package(archive(), d)


def test_repack_manifest_and_preserve_config():
    import hashlib
    import json
    source = archive({'agent/nested/agent.py': 'class Supervisor: pass',
        'config.yaml': 'session_history:\n  enabled: true\n',
        'scorers/domain/old.yaml': 'name: old',
        'agentops-manifest.json': '{}'})
    result, config, _ = generate_package(source, definition())
    files, _ = inspect_archive(result)
    manifest = json.loads(files['agentops-manifest.json'])
    assert 'agentops-manifest.json' not in manifest['files']
    assert all(hashlib.sha256(files[n]).hexdigest() == digest for n, digest in manifest['files'].items())
    assert 'scorers/domain/old.yaml' not in files
    assert config['session_history']['enabled'] is True


def test_shared_scorer_loader_consumes_export(tmp_path):
    import importlib.util
    from pathlib import Path
    loader_file = Path(__file__).resolve().parents[2] / 'src/agent_development/agent_evaluation/evaluation/scorer_loader.py'
    spec = importlib.util.spec_from_file_location('portal_test_shared_scorers', loader_file)
    loader = importlib.util.module_from_spec(spec); spec.loader.exec_module(loader)
    package, config, _ = generate_package(archive(), definition())
    files, _ = inspect_archive(package)
    for name, content in files.items():
        path = tmp_path / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(content)
    resolved = loader._resolve_domain_scorer_configs(config['evaluation']['domain_scorers'], str(tmp_path / 'scorers'))
    assert len(resolved) == 1
    assert resolved[0]['criteria'] == 'Correctness'
    assert loader.get_scorer_score_ranges(config['evaluation'], str(tmp_path / 'scorers')) == {'quality': (1, 5)}


def test_conventional_fallback():
    d = definition(); d['inference'] = {'target_protocol': 'responses'}
    package, config, _ = generate_package(archive({'agent/Agent.py': 'class ChatModel: pass'}), d)
    assert inspect_archive(package)[0]['agent/Agent.py']
    d['inference'] = {'target_module': 'missing', 'target_class': 'ChatModel'}
    with pytest.raises(ValueError, match='missing'):
        generate_package(archive({'agent/Agent.py': 'class ChatModel: pass'}), d)


def test_conflicting_archive_paths():
    with pytest.raises(ValueError, match='conflicting'):
        inspect_archive(archive({'agent/nested': 'file', 'agent/nested/agent.py': 'class A: pass'}))
