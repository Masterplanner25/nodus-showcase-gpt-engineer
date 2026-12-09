"""
resume_demo.py — a crashed build RESUMES instead of restarting, and does not
redo the expensive model call for the step that had already finished.

Two real OS processes:

  Phase 1 runs gpte_flow.nd. gen_code completes; at the next step's model call
     the process is hard-killed with os._exit (no finally, no cleanup).

  Phase 2 is a fresh process. It asks Nodus to resume the stored run. Nodus
     rebuilds the program, sees that gen_code is complete, and runs only what is
     left: gen_entrypoint and execute.

Who does what:

  * The RUNTIME stores the run (which steps finished, and what they returned) and
    decides what is left. Nothing here caches or replays a model response.
  * The HOST carries std:memory across, because that is process-local RAM and is
    not part of a stored run. It saves a snapshot and loads it again.

Run:
    pip install -r requirements.txt
    python resume_demo.py
"""

import glob
import json
import os
import shutil
import subprocess
import sys
import time

from nodus.runtime.embedding import NodusRuntime
from nodus.services.memory_runtime import MemoryStore
from nodus.tooling.runner import resume_workflow_in_vm
from nodus_lang_workflow.runner import WorkflowFrameworkRunner
from nodus_lang_workflow.store import SQLiteWorkflowStore

import host

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "output_resume")
STATE = os.path.join(HERE, ".resume")            # what the host saves, plus the run store
MEMORY = os.path.join(STATE, "memory.json")
RUNS_DB = os.path.join(STATE, "runs.sqlite3")
GRAPHS = os.path.join(HERE, ".nodus", "graphs")  # what the runtime saves
CRASH_EXIT = 137

# A live process holds a claim on its run, so two processes cannot both resume it.
# A dead one's claim has to expire first. The default is 30 s; the demo waits 1.
CLAIM_TTL_MS = 1000


def build_runtime(llm, store: MemoryStore) -> NodusRuntime:
    runner = WorkflowFrameworkRunner(SQLiteWorkflowStore(RUNS_DB, claim_ttl_ms=CLAIM_TTL_MS))
    rt = NodusRuntime(timeout_ms=None, max_steps=None, allowed_paths=[OUT],
                      memory_store=store, workflow_runner=runner)
    diff = host.DiffEngine()
    reg = rt.register_function
    reg("user_prompt", lambda: host.PROMPT, arity=0)
    reg("workdir", lambda: OUT, arity=0)
    reg("improve_instruction", lambda: "", arity=0)   # skip improve: the demo is the build
    reg("llm", llm, arity=2)
    reg("parse_files", host.parse_files, arity=1)
    reg("extract_code", host.extract_code, arity=1)
    reg("file_count", host.file_count, arity=1)
    reg("files_summary", host.files_summary, arity=1)
    reg("write_files", host.write_files, arity=2)
    reg("confirm", lambda command: False, arity=1)
    reg("parse_diffs", diff.parse_diffs, arity=1)
    reg("apply_diffs", diff.apply_diffs, arity=2)
    reg("improve_user", host.improve_user_mock, arity=2)
    reg("retry_note", diff.retry_note, arity=1)
    return rt


def say(text: str) -> None:
    # Straight to the OS: the runtime captures a print made inside a step, and a
    # crash would lose it.
    os.write(1, (text + "\n").encode())


# ================================ PHASE 1 (crash) ================================
def phase1() -> int:
    for d in (STATE, OUT, os.path.join(HERE, ".nodus")):
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs(STATE)

    store, model = MemoryStore(), host.make_llm()

    def llm(system: str, user: str) -> str:
        if "bash script" in system:          # gen_entrypoint: the crash point
            with open(MEMORY, "w", encoding="utf-8") as fh:
                json.dump(store.snapshot(), fh)
            say("[phase1] gen_code done; CRASHING in gen_entrypoint")
            os._exit(CRASH_EXIT)
        return model(system, user)

    say("[phase1] starting build")
    build_runtime(llm, store).run_file(os.path.join(HERE, "gpte_flow.nd"))
    say("[phase1] UNEXPECTED: the build finished without crashing")
    return 1


# ================================ PHASE 2 (resume) ===============================
def resume(rt: NodusRuntime, run_id: str) -> dict:
    """Resume the stored run, waiting out the dead process's claim on it."""
    deadline = time.monotonic() + 15
    while True:
        result, _ = resume_workflow_in_vm(rt.new_vm(), run_id, timeout_ms=None)
        claimed = not result["ok"] and "already claimed" in result["error"]["message"]
        if not claimed or time.monotonic() > deadline:
            return result
        time.sleep(0.1)


def phase2() -> int:
    found = glob.glob(os.path.join(GRAPHS, "*.checkpoint.json"))
    if len(found) != 1:
        say(f"[phase2] expected one stored run, found {len(found)}")
        return 1
    with open(found[0], encoding="utf-8") as fh:
        saved = json.load(fh)
    labels = [c["label"] for c in saved["checkpoints"]]
    say(f"[phase2] found run {saved['graph_id']}: checkpoints={labels}")

    store = MemoryStore()
    with open(MEMORY, encoding="utf-8") as fh:
        store.load_snapshot(json.load(fh))
    say(f"[phase2] restored std:memory: keys={store.keys()}")

    calls, model = {"gen_code": 0, "gen_entrypoint": 0}, host.make_llm()

    def llm(system: str, user: str) -> str:
        calls["gen_entrypoint" if "bash script" in system else "gen_code"] += 1
        return model(system, user)

    rt = build_runtime(llm, store)
    result = resume(rt, saved["graph_id"])
    rt.shutdown()
    if not result["ok"]:
        say(f"[phase2] resume failed: {result['error']['message']}")
        return 1

    produced = sorted(os.listdir(OUT)) if os.path.isdir(OUT) else []
    say(f"[phase2] steps: {result['result']['statuses']}")
    say(f"[phase2] model calls this run: gen_code {calls['gen_code']} (already done), "
        f"gen_entrypoint {calls['gen_entrypoint']} (new)")
    say(f"[phase2] produced files: {produced}")
    ok = (calls == {"gen_code": 0, "gen_entrypoint": 1}
          and produced == ["README.md", "entrypoint.sh", "main.py"])
    say("RESUME: PASS - the runtime resumed the build; gen_code was not redone"
        if ok else "RESUME: FAIL")
    return 0 if ok else 1


# ================================ orchestrator ==================================
def main() -> int:
    if "--phase" in sys.argv:
        return phase1() if sys.argv[sys.argv.index("--phase") + 1] == "1" else phase2()

    def run(phase: str) -> int:
        # cwd=HERE: the runtime keeps its .nodus/ directory under the cwd.
        return subprocess.run([sys.executable, os.path.abspath(__file__), "--phase", phase],
                              cwd=HERE).returncode

    say("PHASE 1 - build, and crash after gen_code")
    code = run("1")
    say(f"[driver] phase 1 exited with code {code} ({CRASH_EXIT} = crashed as designed)\n")
    if code != CRASH_EXIT:
        return 1
    say("PHASE 2 - a fresh process resumes the run")
    return run("2")


if __name__ == "__main__":
    raise SystemExit(main())
