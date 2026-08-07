# Next step (tracked): wire the real LLM path

**Status:** ✅ DONE (steps 1–3). Implemented in `gpte_real.py`, auto-selected by
`host.py` when a provider is configured; verified end-to-end by
`test_real_wiring.py` (real preprompts + real `chat_to_files`/diff parsers, only
the network stubbed). `regex` was installed for the parsers. Remaining: a live
run against a paid provider (needs a key + `pip install anthropic`/`openai`), and
optional step 4 below. The notes below are kept as the implementation record.

**Goal:** replace the mock `make_llm()` + the mock `DiffEngine`/`parse_files` in
`host.py` with (1) a real model via `nodus-llm` and (2) GPT Engineer's actual
`chat_to_files` / `diff` parsers — without touching `gpte_flow.nd`. The flow is
already correct; only the host's *content* layer changes. That is the whole
point of the runtime/content split.

## 1. Real model via `nodus-llm`

`nodus-llm` (`C:\dev\nodus-llm`) ships concrete OpenAI / Anthropic /
OpenAI-compat providers + credential failover.

```python
from nodus_llm.failover import FailoverClient
from nodus_llm.profile import CredentialProfile

# e.g. Anthropic; key from env, never hard-coded
client = FailoverClient(profiles=[CredentialProfile(provider="anthropic", model="claude-opus-4-8", api_key=os.environ["ANTHROPIC_API_KEY"])])

def llm(system: str, user: str) -> str:
    return client.chat(system=system, user=user)   # returns str
```

Then register it: `reg("llm", llm, arity=2)`. Drop `make_llm()`.

- Install: `pip install "nodus-llm[anthropic]"` (or `[openai]`).
- `nodus-llm.chat()` returns a plain `str` — **no token streaming** (matrix #27);
  fine here since the flow consumes a whole response per step.
- Keep `timeout_ms=None` on the runtime (real calls take seconds; EMBED-001).

## 2. GPT Engineer's real parsers

Import the originals from the clone instead of the mock:

```python
import sys
sys.path.insert(0, r"C:\codev\gpt engineer\gpt-engineer")
from gpt_engineer.core.chat_to_files import chat_to_files_dict, parse_diffs, apply_diffs
from gpt_engineer.core.files_dict import FilesDict, file_to_lines_dict
```

Wire them to the host-function names `gpte_flow.nd` already calls:

| Host fn in flow | Replace mock with |
|---|---|
| `parse_files(chat)` | `lambda chat: dict(chat_to_files_dict(chat))` |
| `extract_code(chat)` | the ` ```...``` ` regex from `steps.gen_entrypoint` (`steps.py:196`) |
| `parse_diffs(chat)` | `lambda chat: parse_diffs(chat, diff_timeout=3)` |
| `apply_diffs(files, diffs)` | port `steps.salvage_correct_hunks` (`steps.py:341`): run `diff.validate_and_correct(file_to_lines_dict(...))`, collect problems as `errors`, `apply_diffs(...)`, return `{"files": dict(files), "errors": errors}` |
| `write_files(dir, files)` | unchanged (already real disk I/O) |

The `errors` list `apply_diffs` returns is what drives the bounded loop in
`improve_app` — with the real `validate_and_correct`, the retries become genuine
diff-format self-correction (the real `MAX_EDIT_REFINEMENT_STEPS = 3`).

## 3. Real prompts (optional, higher fidelity)

The flow's inline `code_system()` / `improve_system()` are stubs. For real
fidelity, load GPT Engineer's preprompts and pass them through host functions:

```python
from gpt_engineer.core.preprompts_holder import PrepromptsHolder
from gpt_engineer.core.default.paths import PREPROMPTS_PATH
pp = PrepromptsHolder(PREPROMPTS_PATH).get_preprompts()
# build setup_sys_prompt(pp) / setup_sys_prompt_existing_code(pp) and expose as host fns
```

## 4. Verify

- Real run writes a working app to `output/`; `GPTE_EXECUTE=1` should run its
  entrypoint via Nodus's sandboxed `subprocess.shell` (set `allowed_paths` to
  `output/`, `allow_subprocess=True` — already configured). ✅ verified: the human
  gate accepts and the entrypoint runs (`execute: 0`).
- Keep the mock path behind an env flag (`GPTE_MOCK=1`) so the no-key demo still
  works for CI / showcase purposes.

## 4b. Checkpoint resume — ✅ DEMONSTRATED (`resume_demo.py`)

The README's headline "Nodus adds resumable builds" is now concrete, not asserted.
`resume_demo.py` runs two OS processes: phase 1 builds, the runtime durably
checkpoints `code_generated`, then the process is hard-killed (`os._exit(137)`);
phase 2 (fresh process) reads the on-disk checkpoint, restores the host snapshot,
and completes the build with **0** model calls for the already-done `gen_code`.
`gpte_flow.nd` is unchanged.

**Finding (Nodus runtime limitation, filed as [#322](https://github.com/Masterplanner25/Nodus/issues/322)):**
the core `resume_workflow` builtin cannot cleanly resume `gpte_flow.nd`.
`_rebuild_workflow_graph` re-executes
the workflow's whole source module (`workflow_source_code = vm.source_code`,
`orchestration/workflow_lowering.py:307`), so for a *self-invoking* single-file
flow it re-runs the top-level `run_workflow` (fresh graph + side effects) rather
than resuming; the in-script builtin call also never returns cleanly. It also does
not restore `std:memory` (only the workflow `state {}` block is checkpointed).
The runtime's own checkpoint tests pass only because their steps are side-effect-
free. `resume_demo.py` therefore drives resume from the durable on-disk checkpoint
in the host — faithful to the runtime/content split. A runtime fix would embed only
the workflow definition (not the driver) and/or add a `NodusRuntime.resume(...)`
that skips top-level re-execution.

## 5. Honest framing to preserve

`gpte_flow.nd` does **not** change — that is the deliverable. Document that the
only edits were in the host's content layer, which is exactly the boundary the
coverage analysis draws between "runtime" (Nodus) and "application" (host).
