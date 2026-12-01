"""Run against the explicit local-mode server on port 8127 (requires Chrome)."""
import argparse
from playwright.sync_api import sync_playwright
from io import BytesIO
from zipfile import ZipFile
parser=argparse.ArgumentParser()
parser.add_argument('--url', default='http://127.0.0.1:8127')
parser.add_argument('--profile')
args=parser.parse_args()
headers={}
if args.profile:
    from databricks.sdk import WorkspaceClient
    headers=WorkspaceClient(profile=args.profile).config.authenticate()
elif args.url != 'http://127.0.0.1:8127':
    parser.error('Choose an explicit --profile for a deployed App')
out=BytesIO()
with ZipFile(out,'w') as z:z.writestr('agent/nested/agent.py','class Supervisor: pass')
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless=True)
    page=browser.new_page(viewport={'width':1440,'height':1080},extra_http_headers=headers)
    errors=[];page.on('pageerror',lambda e: errors.append(str(e)))
    page.goto(args.url)
    page.get_by_text('Lakebase' if args.profile else 'temporary local memory',exact=True).wait_for()
    page.locator('#zip').set_input_files({'name':'agent.zip','mimeType':'application/zip','buffer':out.getvalue()})
    page.get_by_text('Package inspected. Select your public target class.').wait_for()
    page.get_by_label('Agent name',exact=True).fill('customer_support')
    page.get_by_role('button',name='Continue →').click()
    page.get_by_role('button',name='+ Add guardrail').click()
    page.get_by_label('Policy name',exact=True).fill('sensitive_data')
    page.get_by_role('dialog').get_by_label('Response evaluation',exact=True).select_option('streaming')
    page.get_by_role('button',name='Save policy',exact=True).click()
    assert page.locator('#summary-policies').inner_text() == '1 enabled policies'
    page.get_by_role('switch',name='Enable sensitive_data').click()
    assert page.locator('#summary-policies').inner_text() == '0 enabled policies'
    page.get_by_role('switch',name='Enable sensitive_data').click()
    page.get_by_role('button',name='Edit sensitive_data',exact=True).click()
    page.get_by_label('Policy name',exact=True).fill('cancelled_name')
    page.get_by_role('button',name='Cancel',exact=True).click()
    assert page.get_by_text('sensitive_data',exact=True).is_visible()
    page.locator('#release').select_option('full')
    assert page.locator('#release-badge').inner_text() == 'Full response'
    page.locator('#release').select_option('streaming')
    assert page.locator('#release-badge').inner_text() == 'Progressive streaming'
    page.get_by_role('button',name='Continue →').click()
    page.get_by_label('Evaluation judge endpoint',exact=True).fill('judge-endpoint')
    page.get_by_role('button',name='+ Add scorer').click()
    page.get_by_role('button',name='Save scorer',exact=True).click()
    page.get_by_role('button',name='Continue →').click()
    page.get_by_role('button',name='Validate configuration').click()
    page.get_by_text('Structural validation passed.',exact=False).wait_for()
    page.get_by_role('button',name='Save revision & prepare ZIP').click()
    page.get_by_text('Validated revision saved.',exact=False).wait_for()
    with page.expect_download() as dl:page.get_by_text('Download team package ↓').click()
    assert dl.value.suggested_filename=='agentops-team.zip'
    page.screenshot(path='/tmp/agentops-portal-walkthrough.png',full_page=True)
    page.set_viewport_size({'width':390,'height':844})
    page.locator('[data-nav="1"]').count()  # sidebar is hidden at this viewport
    page.locator('[data-step="1"]').click()
    assert page.get_by_role('heading',name='Guardrail policies',exact=True).is_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), page.evaluate("() => [...document.querySelectorAll('body *')].filter(e=>e.getBoundingClientRect().right>390 && e.getBoundingClientRect().width).map(e=>[e.tagName,e.id,e.className,e.getBoundingClientRect().width,e.getBoundingClientRect().right]).slice(0,20)")
    assert not errors,errors
    print('PASS: upload → policy → rubric → validate → save revision → ZIP download; no browser errors')
    browser.close()
