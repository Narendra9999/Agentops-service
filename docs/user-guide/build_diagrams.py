"""Rebuild vector figures; requires the Graphviz dot executable."""
from pathlib import Path
from html import escape
import subprocess
root=Path(__file__).resolve().parent / 'assets'
root.mkdir(exist_ok=True)
common='''graph [bgcolor="white",pad="0.22",nodesep="0.32",ranksep="0.40",fontname="Helvetica",fontsize=12]; node [shape=box,style="rounded,filled",fontname="Helvetica",fontsize=12,margin="0.18,0.14",color="#93B4DA",fillcolor="#EAF2FC",fontcolor="#16324F"]; edge [color="#64748B",arrowsize=0.7,penwidth=1.3];'''
architecture='''digraph G { rankdir=TB; %s
caller [label="Your application / API caller",fillcolor="#FFF3D6",color="#D9B65C"];
serving [label="Databricks Model Serving",fillcolor="#FFF3D6",color="#D9B65C"];
wrapper [label="AgentOPS serving wrapper\nLoad target · adapt public protocol"];
input [label="Input controls\nHistory / context · guardrail checks"];
agent [label="Your agent\nSingle agent or supervisor",fillcolor="#E8F5EA",color="#86B692"];
dependencies [label="Your models, tools and workers",fillcolor="#E8F5EA",color="#86B692"];
output [label="Output controls\nGuardrails · usage / cost · persistence"];
response [label="Checked response / stream",fillcolor="#FFF3D6",color="#D9B65C"];
caller -> serving -> wrapper -> input -> agent -> output -> response;
agent -> dependencies [dir=both]; {rank=same; agent; dependencies;}
}'''%common
deployment='''digraph G { rankdir=TB; %s
source [label="Team integration package\nAgent + YAML + assets + scorers + fixtures",fillcolor="#E8F5EA",color="#86B692"];
setup [label="1  Prepare resources\nReuse / set up vector search when needed"];
register [label="2  Register wrapped model\nPackage code, assets, dependencies and auth"];
pre [label="3  Pre-deployment evaluation\nRun fixtures and quality gates"];
deploy [label="4  Deploy serving endpoint\nSelect version, compute and traffic"];
validate [label="5  Smoke test + post-deployment evaluation\nCheck the deployed agent"];
source -> setup -> register -> pre -> deploy -> validate;
}'''%common
for name,dot in [('architecture',architecture),('deployment',deployment)]:
 (root/(name+'.dot')).write_text(dot)
 subprocess.run(['dot','-Tsvg',str(root/(name+'.dot')),'-o',str(root/(name+'.svg'))],check=True)

def sequence(name,stream=False):
 w=920;cols=[85,330,580,830]
 labels=['Caller','AgentOPS','Guardrails','Your agent']
 rows=([ (0,1,'1  Send streaming request'),(1,2,'2  Check input'),(2,1,'3  Allow / mask or block'),(1,3,'4  Open target stream'),(3,1,'5  Receive public text block'),(1,2,'6  Evaluate pending output'),(2,1,'7  Approve / mask or block'),(1,0,'8  Release checked text'),(1,1,'Repeat 5–8 for subsequent blocks'),(3,1,'9  Receive completed answer'),(1,1,'10  Finalize checks, usage and history'),(1,0,'11  Send terminal item + metadata') ] if stream else [(0,1,'1  Send request'),(1,1,'2  Create request scope; load context'),(1,2,'3  Check input'),(2,1,'4  Allow / mask or block'),(1,3,'5  Invoke target agent'),(3,1,'6  Return completed answer'),(1,2,'7  Check output'),(2,1,'8  Approve / redact or block'),(1,1,'9  Finalize usage, cost and history'),(1,0,'10  Return checked response + metadata')])
 h=115+len(rows)*64
 svg=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">','<defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 Z" fill="#48627A"/></marker></defs>',f'<rect width="{w}" height="{h}" fill="white"/>']
 for i,(x,label) in enumerate(zip(cols,labels)):
  fill='#E8F5EA' if i==3 else '#FFF3D6' if i==0 else '#EAF2FC'
  svg.extend([f'<rect x="{x-77}" y="12" width="154" height="44" rx="8" fill="{fill}" stroke="#9AB0C5"/>',f'<text x="{x}" y="39" text-anchor="middle" font-family="Helvetica,Arial,sans-serif" font-size="17" fill="#16324F">{label}</text>',f'<line x1="{x}" y1="60" x2="{x}" y2="{h-18}" stroke="#B7C5D1" stroke-dasharray="5,5"/>'])
 for j,(a,b,text) in enumerate(rows):
  y=105+j*64;x1=cols[a];x2=cols[b]
  if a==b:
   svg.extend([f'<rect x="{x1-138}" y="{y-22}" width="276" height="42" rx="5" fill="#F1F5F9" stroke="#CBD5E1"/>',f'<text x="{x1}" y="{y+4}" text-anchor="middle" font-family="Helvetica,Arial,sans-serif" font-size="14" fill="#334155">{escape(text)}</text>'])
  else:
   mid=(x1+x2)/2
   svg.extend([f'<line x1="{x1}" y1="{y+13}" x2="{x2}" y2="{y+13}" stroke="#48627A" stroke-width="1.6" marker-end="url(#arrow)"/>',f'<text x="{mid}" y="{y-1}" text-anchor="middle" font-family="Helvetica,Arial,sans-serif" font-size="14" fill="#16324F">{escape(text)}</text>'])
 svg.append('</svg>');(root/(name+'.svg')).write_text('\n'.join(svg))
sequence('request-sequence');sequence('stream-sequence',True)
