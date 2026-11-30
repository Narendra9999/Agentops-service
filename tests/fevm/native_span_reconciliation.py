"""Reconcile completed endpoint cases against native model spans (read-only).

Example:
 DATABRICKS_CONFIG_PROFILE=fevm-naren python tests/fevm/native_span_reconciliation.py \
   --cases /path/to/endpoint-results.json --output /tmp/reconciliation.json

Cases must contain name, trace_id and response tags from completed requests.
Only progressive_mask cases are selected, matching the streaming validation harness.
"""
import argparse
import os
import json
from pathlib import Path
import mlflow
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--cases', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
args=parser.parse_args()
if not os.environ.get('DATABRICKS_CONFIG_PROFILE'):
 parser.error('Set an explicitly selected DATABRICKS_CONFIG_PROFILE')
mlflow.set_tracking_uri('databricks')
results=[]
for case in json.loads(args.cases.read_text()):
 if not case['name'].startswith('progressive_mask'):continue
 trace=mlflow.get_trace(case['trace_id'])
 spans=[]; totals={k:{'prompt':0,'completion':0,'total':0,'requests':0} for k in ('agent','guardrail')}
 missing=[]
 for s in trace.data.spans:
  if str(s.span_type) not in ('LLM','CHAT_MODEL'):continue
  u=s.attributes.get('mlflow.chat.tokenUsage')
  if isinstance(u,str):u=json.loads(u)
  category='guardrail' if s.name=='guardrail_judge_model' else 'agent'
  spans.append({'name':s.name,'span_id':s.span_id,'category':category,'usage':u})
  if not u:missing.append(s.name);continue
  for key,raw in [('prompt','input_tokens'),('completion','output_tokens'),('total','total_tokens')]:totals[category][key]+=int(u.get(raw,0))
  totals[category]['requests']+=1
 tags=case['tags']; checks={}
 for c,t in totals.items():
  for k in ('prompt','completion','total'):checks[c+'.'+k]=t[k]==int(tags['agentops.tokens.'+c+'.'+k])
  checks[c+'.requests']=t['requests']==int(tags['agentops.llm_requests.'+c])
 for k in ('prompt','completion','total'):checks['aggregate.'+k]=sum(t[k] for t in totals.values())==int(tags['agentops.tokens.'+k])
 checks['no_missing_model_spans']=not missing
 checks['expected_supervisor_calls']=totals['agent']['requests']==3
 checks['unique_model_span_ids']=len({s['span_id'] for s in spans})==len(spans)
 chars=[s.attributes.get('agentops.guardrail.evaluation_chars') for s in trace.data.spans if s.name=='guardrail:unsafe' and s.attributes.get('agentops.guardrail.phase')=='output']
 results.append({'case':case['name'],'trace_id':case['trace_id'],'passed':all(checks.values()),'checks':checks,'totals':totals,'model_spans':spans,'output_judge_evaluation_chars':chars})
args.output.write_text(json.dumps(results,indent=2))
print(json.dumps(results,indent=2))
assert results and all(r['passed'] for r in results)
