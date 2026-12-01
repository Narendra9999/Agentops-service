"""Run against the explicit local-mode server on port 8127 (requires Chrome)."""
from playwright.sync_api import sync_playwright
from io import BytesIO
from zipfile import ZipFile
out=BytesIO()
with ZipFile(out,'w') as z:z.writestr('agent/nested/agent.py','class Supervisor: pass')
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless=True)
    page=browser.new_page(viewport={'width':1440,'height':1080})
    errors=[];page.on('pageerror',lambda e: errors.append(str(e)))
    page.goto('http://127.0.0.1:8127')
    page.get_by_text('temporary local memory',exact=True).wait_for()
    page.locator('#zip').set_input_files({'name':'agent.zip','mimeType':'application/zip','buffer':out.getvalue()})
    page.get_by_text('Package inspected. Select your public target class.').wait_for()
    page.get_by_label('Agent name',exact=True).fill('customer_support')
    page.get_by_role('button',name='Continue →').click()
    page.get_by_role('button',name='＋ Add policy').click()
    page.get_by_label('Policy name',exact=True).fill('sensitive_data')
    page.get_by_label('Response evaluation',exact=True).select_option('streaming')
    page.get_by_role('button',name='Continue →').click()
    page.get_by_label('Evaluation judge endpoint',exact=True).fill('judge-endpoint')
    page.get_by_role('button',name='＋ Add scorer').click()
    page.get_by_role('button',name='Continue →').click()
    page.get_by_role('button',name='Validate configuration').click()
    page.get_by_text('Structural validation passed.',exact=False).wait_for()
    page.get_by_role('button',name='Save revision & prepare ZIP').click()
    page.get_by_text('Validated revision saved.',exact=False).wait_for()
    with page.expect_download() as dl:page.get_by_text('Download team package ↓').click()
    assert dl.value.suggested_filename=='agentops-team.zip'
    page.screenshot(path='/tmp/agentops-portal-walkthrough.png',full_page=True)
    assert not errors,errors
    print('PASS: upload → policy → rubric → validate → save revision → ZIP download; no browser errors')
    browser.close()
