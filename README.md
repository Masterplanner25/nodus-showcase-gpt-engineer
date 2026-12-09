# Showcase: GPT Engineer's pipeline, rewritten as a Nodus flow

A small, **runnable** demonstration that GPT Engineer's code-generation pipeline
is, at its core, *orchestration glue* — and that Nodus expresses that glue
natively. This is a **showcase, not a product**: it reimplements the *shape* of
GPT Engineer's `init` + `improve` flow to make the difference visible.

> An architecture audit of GPT Engineer's source
> concluded GPT Engineer "collapses into a single Nodus flow" — every framework
> concern (AI wrapper, steps, memory, human gates, retry loops) is already a
> Nodus primitive. This is that claim, made concrete and executed.

---

## The point in one screen

GPT Engineer's orchestration core — `simple_agent.py` (101 LOC) +
`steps.py` (398 LOC), riding on `base_agent` / `base_memory` /
`base_execution_env` interfaces — becomes **`gpte_flow.nd` (under 100 lines)**:

```
init    →  workflow build_app { step gen_code → step gen_entrypoint → step execute }
improve →  a bounded `while` loop (the diff self-correction loop)
memory  →  std:memory put/get
human   →  a confirm() gate before execution
```

Everything that is genuinely *application content* — the model call, the prompt
text, the "chat → files" and diff parsing, disk I/O — stays in the host
(`host.py`). That split is the lesson: **Nodus owns the flow; the host owns the
content.** It's the same split the audit draws between "runtime" and
"application" responsibilities.

### Run it (no API key needed)

Python 3.10 or newer.

```bash
git clone https://github.com/Masterplanner25/nodus-showcase-gpt-engineer.git
cd nodus-showcase-gpt-engineer
pip install -r requirements.txt
python host.py
```

A deterministic **mock LLM** drives it, so the output is the same every time:

```
[human gate] execute `bash entrypoint.sh` ? -> no (declined)
init: {"gen_code": 2, "gen_entrypoint": "entrypoint.sh", "execute": "skipped"} step(s), [] failed
improve: 1 refinement pass(es), 0 error(s) left
wrote 3 file(s) to ...\output
```

Generated code lands in `output/` (`main.py`, `README.md`, `entrypoint.sh`).
Note `main.py` ends up with a docstring it didn't have after `gen_code` — the
**improve loop's retry** added it (attempt 1 fails diff validation, attempt 2
succeeds), exactly like `steps._improve_loop`.

Knobs:

| Env | Effect |
|---|---|
| `GPTE_PROMPT` | the build prompt |
| `GPTE_IMPROVE` | the improve instruction (empty = skip improve) |
| `GPTE_EXECUTE=1` | run the generated entrypoint. **It runs with your own permissions, unsandboxed**, so think twice with a real model (default: the human gate declines, and the runtime denies subprocesses) |

---

## Side-by-side mapping

| GPT Engineer (Python) | Nodus (`gpte_flow.nd`) | What it showcases |
|---|---|---|
| `SimpleAgent.init()` chaining `gen_code` → `gen_entrypoint` (`simple_agent.py:70`) | `workflow build_app { step gen_code; step gen_entrypoint after gen_code }` | DAG/workflow with `after` deps as **syntax**, not a builder API |
| `gen_code()` / `gen_entrypoint()` calling `ai.start(...)` (`steps.py:121,153`) | `llm(system, user)` host call inside a step | The model is a **host capability**; the flow is Nodus (embedding API) |
| `memory.log(CODE_GEN_LOG_FILE, ...)` (`steps.py:148`) | `memory.put("code_log", chat)` | Process-local namespaced memory |
| `execute_entrypoint()` `input("Y/n")` gate (`steps.py:244`) | `if (confirm("bash entrypoint.sh")) { ... }` | Human-in-the-loop gate |
| `execution_env.upload(files).run(...)` (`steps.py:267`) | `subprocess.shell("bash entrypoint.sh", {"cwd": workdir()})` | Subprocess builtin, denied unless the host grants it |
| `_improve_loop`: `while errors and retries < MAX_EDIT_REFINEMENT_STEPS` (`steps.py:315`) | `while (len(errors) > 0i && retries < 3i) { ... }` | Bounded self-correction loop — the framework's "retry" is one loop |
| `salvage_correct_hunks` → `apply_diffs` (`steps.py:341`) | `apply_diffs(files, parse_diffs(...))` host call | Diff format is **application content**, host-provided |
| `FilesDict` passed between steps | `memory.get("files")` / `memory.put("files", files)` | State flows through Nodus memory, not Python objects |
| `DiskMemory` / `DiskExecutionEnv` interfaces | (none needed) | The interfaces GPT Engineer hand-rolls are runtime concerns Nodus already has |
| — | `checkpoint "code_generated"` | A crash-resumable boundary GPT Engineer **doesn't have** |

---

## What this proves (and what it doesn't)

**Proves:**
- The *orchestration* of a real coding agent is small and declarative in Nodus:
  steps + dependencies + a bounded loop + a human gate + shared memory.
- The runtime/content boundary is clean — the host supplies only the model and
  the file/diff conventions, which is precisely the "application layer Nodus
  hosts" from the coverage analysis.
- Nodus *adds* something the original lacks: `checkpoint` boundaries make the
  build **resumable** — and this is now *demonstrated*, not just asserted (below).

### Crash and resume (demonstrated: `resume_demo.py`)

`resume_demo.py` runs two real OS processes. The first is hard-killed after `gen_code`;
the second resumes the run without repeating the expensive model call:

```bash
python resume_demo.py
```
```
PHASE 1 - build, and crash after gen_code
[phase1] starting build
[phase1] gen_code done; CRASHING in gen_entrypoint
[driver] phase 1 exited with code 137 (137 = crashed as designed)

PHASE 2 - a fresh process resumes the run
[phase2] found run g_xxxxxxxx: checkpoints=['code_generated']
[phase2] restored std:memory: keys=['code_log', 'files']
[phase2] steps: {'gen_code': 'completed', 'gen_entrypoint': 'completed', 'execute': 'completed'}
[phase2] model calls this run: gen_code 0 (already done), gen_entrypoint 1 (new)
[phase2] produced files: ['README.md', 'entrypoint.sh', 'main.py']
RESUME: PASS - the runtime resumed the build; gen_code was not redone
```

- **The runtime** stores the run as it goes, so it survives a hard `os._exit`. On resume
  it rebuilds the program, sees that `gen_code` is complete, and runs only what is left.
  The demo caches no model responses. GPT Engineer has no such boundary.
- **The host** carries `std:memory` across. It is process-local RAM and not part of a
  stored run, so the host saves a snapshot and loads it again. A production deployment
  would back it with a store instead of a JSON file.
- **The flow's driver is in `fn main()`** for this. A rebuild runs the program's top
  level again and skips `main()`; at the top level, Nodus refuses the resume instead of
  repeating the driver's file writes.

### Real model

The real path is in `gpte_real.py` and is **auto-selected** when a provider is
configured; otherwise the keyless mock runs. It uses **`nodus-llm`** for the model and
GPT Engineer's **actual** preprompts and `chat_to_files` / diff parsers. Python 3.11 or
3.12:

```bash
pip install "nodus-llm[anthropic]>=0.3.0" regex     # or "nodus-llm[openai]"
pip install --no-deps gpt-engineer==0.3.1           # its parsers only
export ANTHROPIC_API_KEY=...   # or OPENAI_API_KEY, or GPTE_LLM_BASE_URL for a local endpoint
python host.py
```

`--no-deps` matters: GPT Engineer pins old versions of packages its parsers do not use,
one of which (`openai<2`) conflicts with `nodus-llm[openai]`. `GPTE_MOCK=1` forces the mock.

`test_real_wiring.py` runs this path through Nodus with only the model faked.

**Honest caveats:**
- **Mock LLM is the keyless default**; set a provider env var (above) for the real path.
- **Resume is per step, not event-sourced.** A step that was interrupted runs again
  from its top; finished steps do not. Fine for this; not Temporal-grade durability.
- **After a crash, a resume has to wait for the dead process's claim on the run to
  expire.** That is 30 seconds by default; the demo sets one second.
- **The human gate uses a host `confirm()`** for runnability. The production
  Nodus pattern is `nodus-approvals` (real approver-identity verdicts) or
  `workflow_wait` / `resume_workflow` for a durable, out-of-process approval.
- **LOC comparison is orchestration-to-orchestration.** `host.py`
  still carries the content layer — but GPT Engineer carries that *too*, across
  `ai.py` + `chat_to_files.py` + `diff.py` + `files_dict.py` (~1,200 LOC). The
  shrink is in the glue, which is the part Nodus replaces.

---

## Files

| File | What |
|---|---|
| `gpte_flow.nd` | The Nodus flow — `init` workflow + `improve` loop. The artifact. |
| `host.py` | Embedding harness: registers host functions, mock/real LLM, runs the flow. |
| `gpte_real.py` | Real content layer: `nodus-llm` model + GPT Engineer's real parsers/preprompts. |
| `resume_demo.py` | Crash→resume demonstration (two processes). |
| `test_showcase.py` | Runs both demos and checks what they print. CI runs it. |
| `test_real_wiring.py` | The real path through Nodus with a stubbed model. CI runs it. |
| `output/` | Generated code (created on run). |

## Contributing and license

See [CONTRIBUTING.md](CONTRIBUTING.md), and [SECURITY.md](SECURITY.md) to report a
vulnerability. MIT, see [LICENSE](LICENSE).
