"""Databricks Apps entry point. Framework code is staged beside portal/ at deploy."""
import os
from pathlib import Path
import sys
repo_src = Path(__file__).resolve().parents[2] / 'src'
if repo_src.is_dir():
    sys.path.insert(0, str(repo_src))
from portal.api import create_app
app = create_app()
if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='0.0.0.0', port=int(os.environ.get('DATABRICKS_APP_PORT', '8000')))
