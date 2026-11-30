# Databricks notebook source
"""Run mocked/deterministic framework regressions on the FEVM Python environment."""
import json
import os
from pathlib import Path
import subprocess
import shutil
import tempfile
import sys

notebook = dbutils.notebook.entry_point.getDbutils().notebook().getContext().notebookPath().get()
root = Path('/Workspace' + notebook.removeprefix('/Workspace')).parent.parent.parent
workspace_root = root
root = Path(tempfile.mkdtemp(prefix='agentops-guardrail-regression-'))
shutil.copytree(workspace_root, root, dirs_exist_ok=True,
                ignore=shutil.ignore_patterns('__pycache__', '.databricks'))
# Regression tests use the source team's identity, not the isolated endpoint's alias.
source_config = workspace_root / 'tests/fevm/source_supervisor_config.yaml'
if source_config.exists():
    shutil.copyfile(source_config, root / 'src/teams/platform-intelligence-supervisor/config.yaml')
paths = [str(root / 'src'), str(root / 'src/agent_development/agent')]
env = {**os.environ, 'PYTHONPATH': os.pathsep.join(paths), 'AGENTOPS_ENVIRONMENT': 'test',
       'MLFLOW_TRACKING_URI': 'file:///tmp/agentops-guardrail-regression-mlruns',
       'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONPYCACHEPREFIX': '/tmp/agentops-guardrail-pycache',
       'NO_COLOR': '1', 'TERM': 'dumb'}
groups = {
    'integration': ['tests/integration', '--ignore=tests/integration/test_serving_endpoint.py'],
    'unit': ['tests/unit/' + f for f in [
        'test_sensitive_data_detection.py', 'test_pre_llm_guardrails.py', 'test_post_llm_guardrails.py',
        'test_team_runtime.py', 'test_multi_agent_team.py', 'test_model_dependencies.py', 'test_usage_tracking.py']],
}
results = []
for name, args in groups.items():
    run = subprocess.run([sys.executable, '-m', 'pytest', *args, '-q', '-p', 'no:cacheprovider'],
                         cwd=str(root), env=env, capture_output=True, text=True, timeout=600)
    results.append({'group': name, 'passed': run.returncode == 0,
                    'output': (run.stdout + '\n' + run.stderr)[-14000:]})
import mlflow
mlflow.set_experiment('/Shared/agentops-guardrail-validation')
with mlflow.start_run(run_name='guardrail-framework-regressions') as run:
    mlflow.log_dict(results, 'regression-results.json')
    report = {'artifact_run_id': run.info.run_id,
              'groups': [{'group': r['group'], 'passed': r['passed'], 'output': r['output'][-5000:]} for r in results]}
    print(json.dumps(report, indent=2))
    if not all(r['passed'] for r in results):
        raise AssertionError('Regression failure; full output in MLflow run ' + run.info.run_id)
dbutils.notebook.exit(json.dumps(report))
