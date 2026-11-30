"""Generate editable customer presentation. Requires python-pptx."""
from pathlib import Path
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR

ROOT = Path(__file__).resolve().parent
R = Presentation()
R.slide_width, R.slide_height = Inches(13.333), Inches(7.5)
C = dict(teal='123F49', ink='233747', muted='586C7B', orange='E96742', blue='EAF2FC',
         green='E7F4EC', amber='FFF2D7', light='F3F6F8', white='FFFFFF', line='D9E2E8')

def rgb(v): return RGBColor.from_string(C.get(v, v))

def shape(s,x,y,w,h,fill='white',line=None,kind=MSO_SHAPE.ROUNDED_RECTANGLE):
    a=s.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h))
    a.fill.solid();a.fill.fore_color.rgb=rgb(fill)
    a.line.fill.background() if line is None else None
    if line: a.line.color.rgb=rgb(line)
    if kind==MSO_SHAPE.ROUNDED_RECTANGLE:
        try:a.adjustments[0]=0.12
        except Exception:pass
    return a

def text(s,x,y,w,h,value,size=18,color='ink',bold=False,align=None):
    a=s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf=a.text_frame;tf.word_wrap=True
    tf.margin_left=tf.margin_right=Inches(.02);tf.margin_top=tf.margin_bottom=0
    for i,line in enumerate(value.split('\n')):
        p=tf.paragraphs[0] if i==0 else tf.add_paragraph();p.text=line
        p.font.name='Aptos';p.font.size=Pt(size);p.font.bold=bold;p.font.color.rgb=rgb(color)
        p.space_after=Pt(8)
        if align is not None:p.alignment=align
    return a

def slide(title,kicker='AGENTOPS',subtitle=None):
    s=R.slides.add_slide(R.slide_layouts[6]);s.background.fill.solid();s.background.fill.fore_color.rgb=rgb('white')
    text(s,.55,.28,11,.25,kicker,10,'orange',True)
    text(s,.55,.82,12.2,.7,title,30,'teal',True)
    shape(s,.57,1.58,.7,.045,'orange',kind=MSO_SHAPE.RECTANGLE)
    if subtitle:text(s,.57,1.82,12.1,.72,subtitle,17,'muted')
    shape(s,.55,7.08,12.2,.012,'line',kind=MSO_SHAPE.RECTANGLE)
    text(s,.57,7.17,11,.18,'AgentOPS  |  Customer overview',9,'muted')
    text(s,12.2,7.13,.5,.23,f'{len(R.slides):02}',10,'muted',align=PP_ALIGN.RIGHT)
    return s

def card(s,x,y,w,h,title,body,fill='light',number=None):
    shape(s,x,y,w,h,fill)
    offset=.25
    if number:
        text(s,x+.24,y+.2,.5,.35,number,20,'orange',True);offset=.68
    text(s,x+offset,y+.23,w-offset-.22,.55,title,20,'teal',True)
    text(s,x+.25,y+.94,w-.5,h-1.02,body,16,'ink')

def arrow(s,x,y,w=.32,h=.26):
    return shape(s,x,y,w,h,'orange',kind=MSO_SHAPE.CHEVRON)

def note(s,value): s.notes_slide.notes_text_frame.text=value

s=slide('Operate agents consistently. Keep teams in control.',subtitle='A shared operational layer for single agents and multi-agent supervisors on Databricks.')
text(s,.65,2.8,7.1,1.25,'Your agents.\nShared production controls.',38,'teal',True)
text(s,.68,4.55,7,1.1,'Integrate existing implementations with policy enforcement, evaluation, observability and a repeatable deployment lifecycle.',21,'muted')
for j,(a,b) in enumerate([('CONTROL','Guardrails and release policies'),('VISIBILITY','Traces, usage and cost estimates'),('CONSISTENCY','Shared evaluation and deployment')]):
    y=2.75+j*1.05;shape(s,8.55,y,3.95,.86,'blue');text(s,8.78,y+.12,3.5,.2,a,10,'orange',True);text(s,8.78,y+.39,3.45,.32,b,16,'teal',True)
note(s,'AgentOPS wraps the team target through shared model registration. It is not a replacement orchestration framework. This presentation describes implemented capabilities without asserting complete downstream billing visibility or arbitrary automatic instrumentation.')

s=slide('A common operating model across diverse agents',subtitle='Teams can use different agent implementations while adopting the same outer controls.')
for x,t,b,n in [(.6,'Build independently','Keep your orchestration, model clients, tools and worker logic.','01'),(4.76,'Integrate once','Declare the target class, resources and operational policies in team configuration.','02'),(8.92,'Operate consistently','Use shared evaluation, deployment and runtime visibility.','03')]:card(s,x,2.9,3.8,2.65,t,b,'light',n)
text(s,.7,6.12,11.8,.5,'AgentOPS treats a supervisor and a single agent as the same integration boundary.',22,'teal',True)
note(s,'Teams do not need to inherit AgentOPSBase. Responses and Chat Completions public target contracts are supported through adapters. Team topology remains team-owned.')

s=slide('Architecture: one shared boundary around your agent',subtitle='Blue = AgentOPS controls    •    Green = team implementation    •    Amber = platform services')
for x,w,t,f in [(.65,2.15,'Application / API','amber'),(3.28,3.1,'Databricks Model Serving','amber'),(6.9,5.7,'AgentOPS serving boundary','blue')]:
    shape(s,x,2.68,w,.8,f);text(s,x+.15,2.88,w-.3,.48,t,18,'teal',True,PP_ALIGN.CENTER)
arrow(s,2.88,2.97);arrow(s,6.48,2.97)
card(s,3.28,3.78,2.05,1.9,'Input','History/context\nGuardrail checks','blue')
card(s,5.57,3.78,2.05,1.9,'Your agent','Models • tools\nWorkers / graph','green')
card(s,7.88,3.78,2.05,1.9,'Output','Guardrails\nUsage • persistence','blue')
text(s,.7,6.17,11.9,.5,'The serving wrapper loads the target and normalizes public responses; teams retain agent behavior.',18,'muted')
note(s,'The shared AgentOPS wrapper runs inside Databricks Model Serving. At runtime: caller → Model Serving → CostTrackingResponsesModel → AgentOPSMiddleware → target. Input/output blocks show lifecycle ownership. Registration packages the wrapper as the entry point.')

s=slide('Capabilities teams can configure',subtitle='Choose the controls needed for your use case; avoid duplicating operational code inside each agent.')
items=[('Guardrails','Input/output checks, blocking and PII masking.'),('Evaluation','Custom YAML scorers, fixtures and quality gates.'),('Observability','Lifecycle traces and supported native integrations.'),('Usage & cost','Agent/judge token breakdowns and cost estimates.'),('History & memory','Optional session persistence and user recall.'),('Protocol adapters','Responses and Chat Completions targets.'),('Packaging & auth','Dependencies, assets and declared resources.'),('Deployment','Shared registration and validation pipeline.')]
for i,(t,b) in enumerate(items):
    x=.62+(i%4)*3.18;y=2.8+(i//4)*1.87
    shape(s,x,y,3.02,1.62,'light');text(s,x+.2,y+.2,2.62,.4,t,19,'teal',True);text(s,x+.2,y+.74,2.62,.7,b,15,'ink')
note(s,'Optional history requires configured stores and trusted identities. Native tracing requires supported clients. Usage scope must be inspected; recorded local totals do not imply complete remote-worker or Genie billing.')

s=slide('Guardrails: control what enters and leaves the agent',subtitle='Policies are selected in YAML. Teams can add custom judge prompts without changing orchestration code.')
card(s,.65,2.85,3.85,2.5,'Sensitive data','Deterministic detection\nMask by default, or block\nInput and/or output','green')
card(s,4.74,2.85,3.85,2.5,'Built-in judge policies','Unsafe content • jailbreak\nHallucination checks with evidence\nConfigurable model and prompt','blue')
card(s,8.83,2.85,3.85,2.5,'Custom team policies','Bring a policy prompt\nChoose phase, rank and action\nInspect decisions in responses','amber')
shape(s,.65,5.72,12.03,.77,'light');text(s,.9,5.95,11.5,.4,'Release options: evaluate the full answer, or check compatible streaming blocks before release.',18,'teal',True)
note(s,'PII has 13 requested format classifications. LLM policies require a judge endpoint; confidence is informational. Invalid or unavailable evaluations fail closed. Lower ranks execute first on input and last on output. Incremental policies cannot retract text already released; no 500 ms pause flush is implemented. Deterministic PII retains a masking tail. Hallucination detection is evidence-dependent, not independent fact verification.')

s=slide('Evaluation: make quality criteria explicit',subtitle='Runtime guardrails enforce policy. Evaluation measures quality and determines deployment readiness.')
for x,t,b,n in [(.65,'Define','Create team YAML rubrics and representative golden/adversarial fixtures.','01'),(4.75,'Evaluate','Run selected domain, built-in or LLM-judge scorers before and after deployment.','02'),(8.85,'Gate','Apply thresholds and review results before accepting the deployment.','03')]:card(s,x,2.85,3.82,2.65,t,b,'blue',n)
text(s,.75,5.98,11.85,.6,'Examples: grounded answers • cost-estimation assumptions • faithful citations • expected outputs',20,'teal',True)
note(s,'Domain types include guidelines, rubric, keyword, expected_facts and expected_output. Rubrics use explicit score anchors; Boolean/pass-rate and 1–5 metrics need thresholds on their own scales. Some custom offline scorers are not serializable for remote production-monitor registration.')

s=slide('Visibility: understand execution and operational overhead',subtitle='Trace the lifecycle, identify failures and separate agent work from guardrail evaluation.')
card(s,.65,2.9,5.85,2.8,'Execution visibility','Shared lifecycle and error stages\nNative model/tool spans for supported integrations\nTrace and response metadata for investigation','blue')
card(s,6.75,2.9,5.85,2.8,'Usage and cost visibility','Prompt, completion and total tokens\nAgent versus guardrail breakdowns\nCall counts, estimates and missing-usage status','green')
text(s,.75,6.02,11.85,.55,'Scope matters: remote-worker internals need propagation or explicit reporting; estimates are not invoices.',18,'muted')
note(s,'Supported native toggles are LangChain and OpenAI. They instrument supported operations, not arbitrary customer code. Hidden chain of thought is not exposed. Remote aggregates and joined leaf spans must not be counted twice. Provider-reported usage is preferred; costs use supported configured rates. There is no implied hard spending cap.')

s=slide('Request lifecycle: shared controls, one target invocation',subtitle='The same outer lifecycle applies whether the target is a single agent or a supervisor.')
steps=[('1','Prepare','Request scope\nHistory / context','blue'),('2','Check input','Allow, mask\nor block','blue'),('3','Run agent','Team-owned\nimplementation','green'),('4','Check output','Full response\nor stream blocks','blue'),('5','Finalize','Usage, metadata\nand persistence','blue')]
for i,(n,t,b,f) in enumerate(steps):
    x=.65+i*2.55;shape(s,x,3.04,2.12,2.13,f);text(s,x+.2,3.24,.5,.4,n,25,'orange',True);text(s,x+.2,3.84,1.75,.4,t,19,'teal',True);text(s,x+.2,4.4,1.75,.6,b,15,'ink')
    if i<4:arrow(s,x+2.22,4.02,.23,.22)
text(s,.75,5.78,11.85,.75,'Streaming releases approved text progressively when policies allow it. Final metadata is attached after lifecycle finalization.',21,'teal',True)
note(s,'A blocked input does not invoke the target. Target nonstreaming fallback uses one prediction. Async bridges are compatibility plumbing, not duplicate model calls. Full-response output checks buffer. Cancellation cleanup requires close propagation from the serving transport; arbitrary blocking calls still require timeouts/cooperative cancellation.')

s=slide('What your team provides',subtitle='A small integration package, with code and configuration owned by the team.')
shape(s,.65,2.75,5.5,3.5,'light')
text(s,.95,3.02,4.9,2.85,'my-agent/\n  config.yaml\n  agent/\n  configs/\n  scorers/domain/\n  fixtures/\n  deployment/',23,'teal')
text(s,6.65,2.92,5.8,.55,'Implementation + declarative controls',23,'teal',True)
for i,t in enumerate(['Target module/class and public protocol','Dependencies, prompts and required assets','Resource access and runtime authentication','Policy settings, quality rubrics and test cases']):
    text(s,6.68,3.85+i*.58,5.72,.5,'• '+t,18,'ink')
note(s,'Explicit inference.target_module plus target_class removes the need for a forwarding Agent.py. Conventional Agent.py is fallback for incomplete/absent explicit selection. Nested relative assets can be packaged with model.asset_mappings. A class need not subclass AgentOPSBase. Runtime identities and permissions differ from deployment credentials.')

s=slide('Deployment: a repeatable path to a validated endpoint',subtitle='Teams supply the package. The shared pipeline handles registration, evaluation and deployment stages.')
labels=[('1','Prepare resources','Reuse optional\nvector-search assets'),('2','Register model','Package wrapper,\ntarget and resources'),('3','Evaluate','Run fixtures and\nquality gates'),('4','Deploy','Select version,\ncompute and traffic'),('5','Validate','Smoke tests and\npost-deploy evaluation')]
for i,(n,t,b) in enumerate(labels):
    x=.65+i*2.55;shape(s,x,2.96,2.12,2.42,'blue');text(s,x+.2,3.16,.5,.4,n,25,'orange',True);text(s,x+.2,3.77,1.76,.68,t,19,'teal',True);text(s,x+.2,4.65,1.76,.65,b,15,'ink')
    if i<4:arrow(s,x+2.22,3.98,.23,.22)
shape(s,.65,5.8,12.03,.72,'amber');text(s,.9,6.02,11.5,.4,'CI identity deploys the model; runtime identity must separately access its downstream dependencies.',18,'teal',True)
note(s,'These five visual groups include the six shared stages: vector_search_setup, register_model, pre_deployment_eval, deploy_agent, smoke_test, post_deployment_eval. Teams can reuse/skip unnecessary vector search. Verify READY and NOT_UPDATING plus intended traffic, not readiness alone. Jenkins credentials/run_as do not automatically establish every runtime resource permission.')

s=slide('Start with one agent. Validate the controls you enable.',subtitle='An integration checklist for the first customer team.')
for i,(t,b) in enumerate([('Select the target','Confirm module/class, protocol, dependencies and assets.'),('Configure the boundary','Choose guardrails, evaluation criteria, tracing and resource access.'),('Deploy through the shared pipeline','Validate normal, blocked and streaming requests on the deployed endpoint.'),('Review evidence before rollout','Inspect quality gates, policy decisions, usage scope and failure handling.')]):
    y=2.67+i*.91;shape(s,.7,y,.48,.48,'orange');text(s,.72,y+.08,.43,.3,str(i+1),16,'white',True,PP_ALIGN.CENTER);text(s,1.42,y-.02,10.9,.35,t,21,'teal',True);text(s,1.43,y+.4,10.8,.39,b,16,'muted')
note(s,'Use the AgentOPS Customer Integration Guide for the detailed configuration reference and request/response sequences. Start with a representative agent and meaningful fixtures. Confirm live custom-policy behavior, native usage reconciliation and HTTP-disconnect handling as separate validations. No unverified transport guarantee is implied.')

R.core_properties.title='AgentOPS — Customer functionality overview'
R.core_properties.subject='Architecture, capabilities and customer team integration'
R.core_properties.author='AgentOPS'
R.core_properties.keywords='AgentOPS, agents, guardrails, evaluation, observability, Databricks'
out=ROOT/'AgentOPS-Customer-Overview.pptx'
R.save(out)
print(out)
