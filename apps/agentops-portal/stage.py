"""Build a clean Databricks Apps source directory; never modify framework code."""
from pathlib import Path
import shutil
import argparse
import yaml

source = Path(__file__).resolve().parent
repo = source.parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('destination')
parser.add_argument('--lakebase-endpoint', required=True, help='Confirmed projects/.../branches/.../endpoints/... resource path')
args = parser.parse_args()
destination = Path(args.destination).resolve()
if destination.exists():
    raise SystemExit('Choose a new staging directory')
destination.mkdir(parents=True)
for name in ('app.py', 'app.yaml', 'requirements.txt', 'portal'):
    src = source / name
    if src.is_dir():
        shutil.copytree(src, destination / name, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    else:
        shutil.copy2(src, destination / name)
# Stage exact shared validator sources, without carrying agents, notebooks, or secrets.
for name in ('guardrails/judge.py', 'guardrails/judge_middleware.py', 'guardrails/pii.py', 'inference/target_loader.py'):
    target = destination / 'framework' / name
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(repo / 'src/framework' / name, target)
manifest = yaml.safe_load((destination / 'app.yaml').read_text())
manifest['env'] = [{'name': 'LAKEBASE_ENDPOINT', 'value': args.lakebase_endpoint}]
(destination / 'app.yaml').write_text(yaml.safe_dump(manifest, sort_keys=False))
bundle = yaml.safe_load((source / 'databricks.yml').read_text())
bundle['resources']['apps']['portal']['config'] = manifest
(destination / 'databricks.yml').write_text(yaml.safe_dump(bundle, sort_keys=False))
print(destination)
