# Next steps

Done: the real model path (`gpte_real.py`, using `nodus-llm` and GPT Engineer's own
parsers and preprompts), and crash and resume (`resume_demo.py`).

- **A live run against a paid provider.** The real path is tested with only the model
  faked; nobody has recorded a run with a key.
- **Keep the files in workflow state instead of `std:memory`.** A stored run includes the
  workflow's own `state`, so the host would no longer have to carry memory across a crash.
- **A real approval gate.** `confirm()` is an environment variable here.
  `nodus-approvals`, or `workflow_wait` and `resume_workflow`, would make it durable and
  out of process.
- **A sandbox for the generated code.** `GPTE_EXECUTE=1` runs it unsandboxed.

## Scope to preserve

`gpte_flow.nd` is the deliverable: Nodus owns the flow, and the host owns the content
(the model call, the parsers, disk I/O). A change that moves content into the flow, or
orchestration into the host, loses the point.
