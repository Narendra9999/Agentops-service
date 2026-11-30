"""Build customer guide. Requires: weasyprint, markdown, pygments.

Run: python docs/user-guide/build_pdf.py
Native WeasyPrint libraries (Pango) must also be installed on the build host.
"""
from pathlib import Path
import markdown
from weasyprint import HTML


def build():
    root = Path(__file__).resolve().parent
    body = markdown.markdown((root / 'agentops.md').read_text(),
                             extensions=['tables', 'fenced_code', 'codehilite', 'toc'])
    html = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<title>AgentOPS — Customer integration guide</title>'
            '<meta name="description" content="Team onboarding, architecture, '
            'request flows and configuration reference for AgentOPS.">'
            '<link rel="stylesheet" href="print.css"></head><body>' + body + '</body></html>')
    output = root / 'AgentOPS-Customer-Integration-Guide.pdf'
    HTML(string=html, base_url=str(root)).write_pdf(output)
    print(output)


if __name__ == '__main__':
    build()
