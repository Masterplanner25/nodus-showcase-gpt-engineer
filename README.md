# Showcase: GPT Engineer's pipeline, rewritten as a Nodus flow

A small, **runnable** demonstration that GPT Engineer's code-generation pipeline
is, at its core, *orchestration glue* — and that Nodus expresses that glue
natively. This is a **showcase, not a product**: it reimplements the *shape* of
GPT Engineer's `init` + `improve` flow to make the difference visible.

> The architecture audit (`C:\codev\gpt engineer\GPT_ENGINEER_ARCHITECTURE_AUDIT.md`)
> concluded GPT Engineer "collapses into a single Nodus flow" — every framework
> concern (AI wrapper, steps, memory, human gates, retry loops) is already a
> Nodus primitive. This is that claim, made concrete and executed.

---

## The point in one screen

GPT Engineer's orchestration core — `simple_agent.py` (101 LOC) +
`steps.py` (398 LOC), riding on `base_agent` / `base_memory` /
`base_execution_env` interfaces — becomes **`gpte_flow.nd` (86 lines)**:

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

```powershell
cd C:\codev\nodus-showcase-gpt-engineer
PYTHONPATH="C:/dev/Coding Language/src" "C:/dev/Coding Language/.venv/Scripts/python.exe" host.py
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
| `GPTE_EXECUTE=1` | actually run the entrypoint via Nodus's sandboxed `subprocess.shell` (default: the human gate declines) |

---

## Side-by-side mapping

| GPT Engineer (Python) | Nodus (`gpte_flow.nd`) | What it showcases |
|---|---|---|
| `SimpleAgent.init()` chaining `gen_code` → `gen_entrypoint` (`simple_agent.py:70`) | `workflow build_app { step gen_code; step gen_entrypoint after gen_code }` | DAG/workflow with `after` deps as **syntax**, not a builder API (matrix #3) |
| `gen_code()` / `gen_entrypoint()` calling `ai.start(...)` (`steps.py:121,153`) | `llm(system, user)` host call inside a step | The model is a **host capability**; the flow is Nodus (embedding API, #28/#2) |
| `memory.log(CODE_GEN_LOG_FILE, ...)` (`steps.py:148`) | `memory.put("code_log", chat)` | Process-local namespaced memory (#18) |
| `execute_entrypoint()` `input("Y/n")` gate (`steps.py:244`) | `if (confirm("bash entrypoint.sh")) { ... }` | Human-in-the-loop gate (#4) |
| `execution_env.upload(files).run(...)` (`steps.py:267`) | `subprocess.shell("cd ... && bash entrypoint.sh", {})` | Sandboxed subprocess builtin (#23) |
| `_improve_loop`: `while errors and retries < MAX_EDIT_REFINEMENT_STEPS` (`steps.py:315`) | `while (len(errors) > 0i && retries < 3i) { ... }` | Bounded self-correction loop — the framework's "retry" is one loop |
| `salvage_correct_hunks` → `apply_diffs` (`steps.py:341`) | `apply_diffs(files, parse_diffs(...))` host call | Diff format is **application content**, host-provided |
| `FilesDict` passed between steps | `memory.get("files")` / `memory.put("files", files)` | State flows through Nodus memory, not Python objects |
| `DiskMemory` / `DiskExecutionEnv` interfaces | (none needed) | The interfaces GPT Engineer hand-rolls are runtime concerns Nodus already has |
| — | `checkpoint "code_generated"` | A crash-resumable boundary GPT Engineer **doesn't have** (#9/#10) |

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

### Checkpoint resume (demonstrated: `resume_demo.py`)

`resume_demo.py` runs two real OS processes to show a crashed build **resume**
instead of restart, without redoing the expensive model call for the completed
step (`gpte_flow.nd` is unchanged):

```powershell
PYTHONPATH="C:/dev/Coding Language/src" "C:/dev/Coding Language/.venv/Scripts/python.exe" resume_demo.py
```
```
PHASE 1 - build, then hard-crash after the 'code_generated' checkpoint
[phase1] gen_code done + checkpointed; flushed snapshot; CRASHING now
[driver] phase 1 exited with code 137 (137 = crashed as designed)

PHASE 2 - fresh process: resume from the durable checkpoint
[phase2] found runtime checkpoint g_xxxxxxxx: labels=['code_generated']
[phase2]   (durable artifact: .nodus\graphs\g_xxxxxxxx.checkpoint.json)
[phase2] restored std:memory snapshot: keys=['files', 'code_log']
[phase2] live model calls this run -> gen_code: 0 (recovered), gen_entrypoint: 1 (new)
RESUME: PASS - resumed from checkpoint, expensive step not redone
```

The split is exactly the showcase's thesis:
- **Runtime** supplies the durability: `checkpoint "code_generated"` writes
  `.nodus/graphs/<id>.json` synchronously (atomic + fsync) the instant it runs, so
  it survives a hard `os._exit` crash. Phase 2 gates the resume on that on-disk
  label — if `gen_code` had crashed *before* checkpointing, there is nothing to
  resume from, which is the correctness the boundary guarantees. GPT Engineer has
  no such boundary.
- **Host** supplies the content persistence: `std:memory` is process-local RAM, so
  the host flushes a snapshot of it (+ the model responses) at the checkpoint and
  restores it on resume — the same "content/IO is the host's job" split the whole
  showcase draws. A production deployment backs `std:memory` with `nodus-memory`
  or a store instead of a JSON file.

### Real model (now wired)

The real LLM path is implemented in `gpte_real.py` and **auto-selected** when a
provider is configured — otherwise the keyless mock runs. It uses **`nodus-llm`**
for the model and GPT Engineer's **actual** `chat_to_files` / diff parsers + real
preprompts (`gpte_flow.nd` is unchanged except `improve_app` now passes files to
the model, faithful to GPT Engineer's improve):

```powershell
pip install regex anthropic        # parsers + a provider SDK
$env:ANTHROPIC_API_KEY="sk-..."    # or OPENAI_API_KEY, or GPTE_LLM_BASE_URL for a local endpoint
PYTHONPATH="C:/dev/Coding Language/src" "C:/dev/Coding Language/.venv/Scripts/python.exe" host.py
# host prints: [mode] REAL (anthropic:claude-opus-4-8)
```

`test_real_wiring.py` proves the full real path end-to-end through Nodus with a
fake provider (real preprompts + real parsers, only the network stubbed) — it
generates `main.py` + `entrypoint.sh` and applies a real diff to add `notes.md`.

**Honest caveats (consistent with `Nodus_Strict_Ecosystem_Coverage.md`):**
- **Mock LLM is the keyless default**; set a provider env var (above) for the real path.
- **`checkpoint` is snapshot-based, not event-sourced** (matrix #9). The build
  resumes from the last snapshot, not a replayed event log. Fine for this; not
  Temporal-grade durability.
- **The resume in `resume_demo.py` is host-orchestrated**, not the core
  `resume_workflow` builtin. That builtin rebuilds a workflow by re-executing its
  whole source module (`workflow_source_code = vm.source_code`), which does not
  compose with a *self-invoking* single-file flow like `gpte_flow.nd` (it would
  re-run the top-level `run_workflow`), and it does not restore `std:memory`. So
  the demo uses the runtime's durable on-disk checkpoint as the truth and does the
  state restore in the host — faithful to the runtime/content split, and honest
  about what the builtin covers today.
- **The human gate uses a host `confirm()`** for runnability. The production
  Nodus pattern is `nodus-approvals` (real approver-identity verdicts) or
  `workflow_wait` / `resume_workflow` for a durable, out-of-process approval.
- **LOC comparison is orchestration-to-orchestration.** `host.py` (169 lines)
  still carries the content layer — but GPT Engineer carries that *too*, across
  `ai.py` + `chat_to_files.py` + `diff.py` + `files_dict.py` (~1,200 LOC). The
  shrink is in the glue, which is the part Nodus replaces.

---

## Files

| File | What |
|---|---|
| `gpte_flow.nd` | The Nodus flow — `init` workflow + `improve` loop. The artifact (unchanged). |
| `host.py` | Embedding harness: registers host functions, mock/real LLM, runs the flow. |
| `gpte_real.py` | Real content layer: `nodus-llm` model + GPT Engineer's real parsers/preprompts. |
| `resume_demo.py` | Crash→resume demonstration of the durable `checkpoint` boundary (two processes). |
| `test_real_wiring.py` | End-to-end proof of the real path through Nodus with a stubbed provider. |
| `output/` | Generated code (created on run). |

See `C:\codev\Nodus_Strict_Ecosystem_Coverage.md` for why GPT Engineer was
picked as the cleanest first showcase (Tier A: a "before picture" that lands
entirely on Nodus's strong rows).
