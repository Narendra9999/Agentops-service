"""Stage the portal and exact shared framework validators before bundle deployment."""
from pathlib import Path
import shutil

project = Path(__file__).resolve().parent
repo = project.parents[1]
target = project / 'build'
target.mkdir(exist_ok=True)
for name in ('app.py', 'app.yaml', 'requirements.txt'):
    shutil.copy2(project / name, target / name)
shutil.copytree(project / 'portal', target / 'portal', dirs_exist_ok=True,
                ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
for name in ('guardrails/judge.py', 'guardrails/judge_middleware.py',
             'guardrails/pii.py', 'inference/target_loader.py'):
    destination = target / 'framework' / name
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(repo / 'src/framework' / name, destination)
print(f'Prepared {target}')
