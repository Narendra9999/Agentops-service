"""Bounded ZIP inspection and team-package generation using shared validators."""
import ast
import hashlib
from io import BytesIO
import json
from pathlib import PurePosixPath, Path
import re
import stat
import tempfile
from zipfile import ZipFile, BadZipFile, ZIP_DEFLATED

import yaml
from framework.guardrails.judge import BUILTIN_PROMPTS
from framework.guardrails.pii import CLASSIFICATIONS
from framework.guardrails.judge_middleware import JudgeGuardrailMiddleware
from framework.inference.target_loader import team_target_entry, inference_target_options

MAX_UPLOAD = 10 * 1024 * 1024
MAX_EXPANDED = 40 * 1024 * 1024


def inspect_archive(data):
    if len(data) > MAX_UPLOAD:
        raise ValueError('ZIP exceeds the 10 MiB upload limit')
    files, targets = {}, []
    try:
        with ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > 1000 or sum(i.file_size for i in entries) > MAX_EXPANDED:
                raise ValueError('ZIP exceeds expanded size or entry limit')
            for entry in entries:
                path = PurePosixPath(entry.filename)
                if (not path.parts or path.is_absolute() or '..' in path.parts or '\\' in entry.filename
                        or ':' in entry.filename or stat.S_ISLNK(entry.external_attr >> 16)
                        or entry.flag_bits & 1):
                    raise ValueError('ZIP contains an unsafe path, symlink, or encrypted entry')
                if entry.is_dir():
                    continue
                name = str(path)
                if name in files:
                    raise ValueError('ZIP contains duplicate paths')
                files[name] = archive.read(entry)
    except (BadZipFile, RuntimeError, NotImplementedError) as exc:
        raise ValueError('Invalid or unsupported ZIP') from exc
    if not files or not any(n.startswith('agent/') for n in files):
        raise ValueError('ZIP must contain an agent/ directory at its root')
    for name in files:
        if any(str(parent) in files for parent in PurePosixPath(name).parents):
            raise ValueError('ZIP has conflicting file and directory paths')
    for name, content in files.items():
        if not name.startswith('agent/') or not name.endswith('.py'):
            continue
        try:
            tree = ast.parse(content)
        except (SyntaxError, UnicodeError) as exc:
            raise ValueError(f'Cannot parse Python source: {name}') from exc
        parts = list(PurePosixPath(name).relative_to('agent').with_suffix('').parts)
        if parts[-1] == '__init__':
            parts.pop()
        if not parts:
            continue
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                targets.append({'module': '.'.join(parts), 'class': node.name})
    return files, targets


def catalog():
    return {'guardrails': ['pii', *BUILTIN_PROMPTS, 'custom'],
            'prompts': BUILTIN_PROMPTS, 'classifications': CLASSIFICATIONS,
            'protocols': ['responses', 'chat_completions'], 'upload_limit': MAX_UPLOAD}


def _generate_package(data, definition):
    if not isinstance(definition, dict):
        raise ValueError('Definition must be an object')
    files, _ = inspect_archive(data)
    name = definition.get('name', '')
    if not re.fullmatch(r'[a-z][a-z0-9_-]{0,62}', name):
        raise ValueError('Agent name must start with a lowercase letter and use letters, numbers, _ or -')
    config = yaml.safe_load(files.get('config.yaml', b'{}')) or {}
    if not isinstance(config, dict):
        raise ValueError('Existing config.yaml must be a mapping')
    if not isinstance(config.get('agent', {}), dict):
        raise ValueError('agent configuration must be a mapping')
    config['agent'] = {**config.get('agent', {}), 'name': name}
    inference = definition.get('inference', {})
    if not isinstance(inference, dict):
        raise ValueError('inference must be an object')
    if inference.get('target_protocol', 'responses') not in catalog()['protocols']:
        raise ValueError('Unsupported target protocol')
    inference_target_options({'inference': inference})
    config['inference'] = inference
    guardrails = definition.get('guardrails', {'enabled': False, 'policies': []})
    if not isinstance(guardrails, dict):
        raise ValueError('guardrails must be an object')
    middleware = JudgeGuardrailMiddleware(guardrails, judge=object())
    config['guardrails'] = guardrails
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for file_name, content in files.items():
            path = root / file_name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        entry = team_target_entry(root / 'agent', config)
        if entry is None:
            raise ValueError('Configured target module is missing; incomplete inference requires Agent.py')
        class_name = inference_target_options(config)['target_class']
        if not any(isinstance(n, ast.ClassDef) and n.name == class_name for n in ast.parse(entry.read_bytes()).body):
            raise ValueError('Configured target class is missing from the target module')
    scorers = definition.get('scorers', [])
    if not isinstance(scorers, list) or any(not isinstance(s, dict) for s in scorers):
        raise ValueError('scorers must be an array of objects')
    if scorers:
        # Team scorer directory takes precedence as a whole in the shared loader.
        files = {n: v for n, v in files.items() if not (n.startswith('scorers/domain/') and n.endswith(('.yaml', '.yml')))}
    seen = set()
    for scorer in scorers:
        scorer_name = scorer.get('name', '')
        if not re.fullmatch(r'[A-Za-z_]\w*', scorer_name) or scorer_name in seen:
            raise ValueError('Scorer names must be unique Python identifiers')
        seen.add(scorer_name)
        if scorer.get('type') != 'rubric' or not scorer.get('criteria', '').strip():
            raise ValueError('Provide rubric type and nonempty criteria for each scorer')
        anchors = [int(n) for n in re.findall(r'(?m)^\s*-?\s*(\d+)\s*[:.]', scorer.get('rubric', ''))]
        if len(set(anchors)) < 2:
            raise ValueError('Rubric needs at least two distinct numbered score anchors')
        if not min(anchors) <= scorer.get('threshold', 4) <= max(anchors):
            raise ValueError('Scorer threshold must be within its rubric scale')
        weight = scorer.get('weight', 1)
        if type(weight) not in (int, float) or not 0 < weight < float('inf'):
            raise ValueError('Scorer weight must be finite and positive')
        files[f'scorers/domain/{scorer_name}.yaml'] = yaml.safe_dump(scorer, sort_keys=False).encode()
    if scorers:
        judge = definition.get('evaluation_judge', '').strip()
        if not judge:
            raise ValueError('Evaluation judge endpoint is required')
        config['evaluation'] = {**config.get('evaluation', {}), 'scorer_mode': 'domain',
            'judge_model': judge, 'domain_scorers': [
                {k: s[k] for k in ('name', 'type', 'weight', 'threshold') if k in s} for s in scorers]}
    datasets = definition.get('datasets', {})
    if not isinstance(datasets, dict):
        raise ValueError('datasets must be an object')
    for kind, rows in datasets.items():
        if kind not in ('golden', 'adversarial') or not isinstance(rows, list) or not rows:
            raise ValueError('Datasets must be nonempty golden/adversarial row arrays')
        if any(not isinstance(row, dict) or not isinstance(row.get('request'), str)
               or not row['request'].strip() for row in rows):
            raise ValueError('Each fixture requires a nonempty request string')
        files[f'fixtures/{kind}_dataset.json'] = json.dumps(rows, indent=2).encode()
    files['config.yaml'] = yaml.safe_dump(config, sort_keys=False).encode()
    files.pop('agentops-manifest.json', None)
    manifest = {'format': 1, 'source_sha256': hashlib.sha256(data).hexdigest(),
                'files': {n: hashlib.sha256(v).hexdigest() for n, v in sorted(files.items())}}
    files['agentops-manifest.json'] = json.dumps(manifest, indent=2).encode()
    output = BytesIO()
    with ZipFile(output, 'w', ZIP_DEFLATED) as archive:
        for file_name, content in sorted(files.items()):
            archive.writestr(file_name, content)
    return output.getvalue(), config, {'output_evaluation': 'incremental' if middleware.incremental_output else 'full',
                                     'checks': ['ZIP inspection', 'Target resolution', 'Guardrail validation', 'Rubric and fixture validation']}


def generate_package(data, definition):
    try:
        return _generate_package(data, definition)
    except (TypeError, AttributeError, KeyError, RecursionError, yaml.YAMLError) as exc:
        raise ValueError('Malformed configuration: check field types and YAML structure') from exc
