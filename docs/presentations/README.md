# AgentOPS customer overview

[Download the PowerPoint](AgentOPS-Customer-Overview.pptx).

An 11-slide customer presentation for a 10–15 minute introduction:

1. Value proposition
2. Common operating model
3. Architecture and ownership
4. Capability overview
5. Guardrails
6. Evaluation and custom scorers
7. Tracing, usage and cost visibility
8. Request lifecycle
9. Team integration package
10. Shared deployment pipeline
11. Getting started

Diagrams, cards and text are editable PowerPoint objects. Speaker notes explain
integration boundaries and limitations. There are no workspace-specific rollout
results or source-control references in the slides.

For implementation details, see the [customer integration guide](../user-guide/agentops.md).

To rebuild, install `python-pptx` in your documentation environment and run:

```bash
python docs/presentations/build_agentops_overview.py
```

The generated file was checked for slide count, speaker notes, customer-specific
reference removal and slide-boundary overflow. Font rendering should be reviewed
in your organization's PowerPoint installation before presenting.
