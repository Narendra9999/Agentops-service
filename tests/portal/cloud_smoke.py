"""Authenticated cloud smoke test; creates one retained validation draft."""
from databricks.sdk import WorkspaceClient
import httpx
from io import BytesIO
from zipfile import ZipFile
import argparse
parser=argparse.ArgumentParser()
parser.add_argument('--profile', required=True)
parser.add_argument('--url', required=True)
args=parser.parse_args()
w=WorkspaceClient(profile=args.profile)
url=args.url.rstrip('/')
with httpx.Client(headers=w.config.authenticate(),timeout=60,follow_redirects=False) as c:
    r=c.get(url+'/api/catalog')
    print('catalog HTTP',r.status_code)
    if r.status_code!=200:
        print(r.text[:400]);raise SystemExit(1)
    assert r.json()['storage']=='Lakebase'
    out=BytesIO()
    with ZipFile(out,'w') as z:z.writestr('agent/nested/example.py','class CustomerAgent: pass')
    r=c.post(url+'/api/drafts',content=out.getvalue(),headers={'Content-Type':'application/zip'})
    print('upload HTTP',r.status_code);assert r.status_code==200,r.text[:400]
    key=r.json()['id']
    definition={'name':'portal_validation','inference':{'target_module':'nested.example','target_class':'CustomerAgent','target_protocol':'responses'},'guardrails':{'enabled':True,'policies':[{'name':'pii','type':'pii','phases':['input','output']}]},'scorers':[]}
    r=c.post(url+f'/api/drafts/{key}/revisions',json={'definition':definition,'expected_version':0})
    print('save HTTP',r.status_code);assert r.status_code==200,r.text[:400]
    r=c.get(url+f'/api/drafts/{key}')
    assert r.status_code==200 and r.json()['definition']['name']=='portal_validation'
    r=c.get(url+f'/api/drafts/{key}/package')
    assert r.status_code==200 and r.content.startswith(b'PK')
    print('PASS: deployed Lakebase upload, revision save, reload, and package download. Draft',key)
