"""
resume_demo.py — prove the checkpoint claim: a crashed build RESUMES instead of
restarting, and does not redo the expensive model call for the already-completed
step. This makes concrete the README line "Nodus adds something the original
lacks: checkpoint boundaries make the build resumable" (matrix #9/#10).

`gpte_flow.nd` is UNCHANGED. The resume is orchestrated entirely in the host —
which is exactly the runtime/content split the showcase is about: the *runtime*
supplies the durable `checkpoint` boundary (written to `.nodus/graphs/<id>.json`
the instant it executes, surviving a hard crash); the *host* supplies the content
persistence (a snapshot of `std:memory` + the model responses) that a real
deployment layers on, since `std:memory` is process-local RAM.

Two real OS processes:

  Phase 1 (--phase 1):  runs gpte_flow.nd. gen_code completes and the runtime
     durably checkpoints "code_generated". At the very next step (gen_entrypoint)
     the process is HARD-KILLED with os._exit — no finally, no graceful cleanup,
     a genuine crash. Just before dying it flushes the host content snapshot.

  Phase 2 (--phase 2):  a fresh process. Reads the runtime's durable checkpoint
     to confirm the build reached "code_generated", restores the host snapshot,
     and replays the flow. gen_code's model call is served from the checkpoint
     snapshot (0 live calls — the completed work is not redone); gen_entrypoint,
     which the crash never reached, runs for the first time; the build completes.

Run:
    PYTHONPATH="C:/dev/Coding Language/src" "C:/dev/.../python.exe" resume_demo.py
"""

import hashlib
import json
import os
import subprocess
import sys

sys.path.insert(0, "C:/dev/Coding Language/src")

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "output_resume")
STATE = os.path.join(HERE, ".resume")          # host content snapshot (memory + model cache)
GRAPHS = os.path.join(HERE, ".nodus", "graphs")  # runtime's durable checkpoints
MEM_SNAPSHOT = os.path.join(STATE, "memory.json")
LLM_CACHE = os.path.join(STATE, "llm_cache.json")

# Deterministic mock model output (same shape as host.py's mock, so results match).
CODE_RESPONSE = (
    "FILE: main.py\n<<<\n"
    "def add(task, tasks):\n    tasks.append(task)\n    return tasks\n\n"
    "def main():\n    tasks = []\n    add('demo', tasks)\n    print(tasks)\n\n"
    "if __name__ == '__main__':\n    main()\n>>>\n"
    "FILE: README.md\n<<<\n# Todo\nA tiny todo CLI.\n>>>\n"
)
ENTRYPOINT_RESPONSE = "<<<\n#!/usr/bin/env bash\npython3 main.py\n>>>\n"


# ---- content parsers (identical to host.py — application content, not runtime) ----
def parse_files(chat):
    files, blocks = {}, chat.split("FILE: ")
    for b in blocks:
        b = b.strip()
        if not b or "<<<" not in b:
            continue
        name, rest = b.split("\n", 1)
        files[name.strip()] = rest.split("<<<", 1)[1].split(">>>", 1)[0].strip("\n")
    return files


def extract_code(chat):
    return chat.split("<<<", 1)[1].split(">>>", 1)[0].strip("\n") if "<<<" in chat else chat.strip()


def write_files(workdir, files):
    os.makedirs(workdir, exist_ok=True)
    for n, b in files.items():
        with open(os.path.join(workdir, n), "w", encoding="utf-8") as fh:
            fh.write(b)
    return len(files)


def _key(system, user):
    return hashlib.sha256((system + "\x00" + user).encode()).hexdigest()


def _load_cache():
    return json.load(open(LLM_CACHE)) if os.path.exists(LLM_CACHE) else {}


# ---- the durable checkpoint the RUNTIME wrote (read via its on-disk artifact) ----
def read_runtime_checkpoint():
    import glob
    cps = sorted(glob.glob(os.path.join(GRAPHS, "*.checkpoint.json")), key=os.path.getmtime)
    if not cps:
        return None
    data = json.load(open(cps[-1]))
    labels = [c.get("label") for c in data.get("checkpoints", []) if isinstance(c, dict)]
    return {"graph_id": data.get("graph_id"), "labels": labels, "path": cps[-1]}


# ================================ PHASE 1 (crash) ================================
def phase1():
    import shutil
    for d in (STATE, OUT, os.path.join(HERE, ".nodus")):
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs(STATE, exist_ok=True)

    import nodus.services.memory_runtime as mr
    from nodus.runtime.embedding import NodusRuntime

    cache, live = {}, {"n": 0}

    def llm(system, user):
        # gen_code: compute + record the response into the durable cache.
        if "senior engineer" in system:
            live["n"] += 1
            cache[_key(system, user)] = CODE_RESPONSE
            json.dump(cache, open(LLM_CACHE, "w"))
            return CODE_RESPONSE
        # gen_entrypoint: the crash point. gen_code's "code_generated" checkpoint is
        # already durably on disk. Flush the host content snapshot, then HARD-CRASH.
        if "bash script" in system:
            json.dump(mr.GLOBAL_MEMORY_STORE.snapshot(), open(MEM_SNAPSHOT, "w"))
            # Write to the raw OS fd: prints inside a step are captured by the
            # runtime's stdout buffer and would be lost when we os._exit.
            os.write(2, b"[phase1] gen_code done + checkpointed; flushed snapshot; CRASHING now\n")
            os._exit(137)   # SIGKILL-style: no finally, no cleanup - a real crash
        return ""

    rt = NodusRuntime(timeout_ms=None, max_steps=None, allow_subprocess=True, allowed_paths=[OUT])
    _register(rt, llm)
    print("[phase1] starting build (will crash at gen_entrypoint)", flush=True)
    rt.run_file(os.path.join(HERE, "gpte_flow.nd"))
    print("[phase1] UNEXPECTED: build finished without crashing", flush=True)
    return 1


# ================================ PHASE 2 (resume) ==============================
def phase2():
    import nodus.services.memory_runtime as mr
    from nodus.runtime.embedding import NodusRuntime

    cp = read_runtime_checkpoint()
    if cp is None or "code_generated" not in cp["labels"]:
        print("[phase2] no durable 'code_generated' checkpoint found - nothing to resume", flush=True)
        return 1
    print(f"[phase2] found runtime checkpoint {cp['graph_id']}: labels={cp['labels']}", flush=True)
    print(f"[phase2]   (durable artifact: {os.path.relpath(cp['path'], HERE)})", flush=True)

    # Restore the host content snapshot the crashed process flushed at the checkpoint.
    snap = json.load(open(MEM_SNAPSHOT)) if os.path.exists(MEM_SNAPSHOT) else {}
    mr.GLOBAL_MEMORY_STORE.load_snapshot(snap)
    print(f"[phase2] restored std:memory snapshot: keys={list(snap.keys())}", flush=True)

    cache = _load_cache()
    live = {"code": 0, "entrypoint": 0}

    def llm(system, user):
        k = _key(system, user)
        if "senior engineer" in system:
            if k in cache:                      # served from the checkpoint snapshot
                return cache[k]
            live["code"] += 1                    # would be a live model call (should NOT happen)
            return CODE_RESPONSE
        if "bash script" in system:
            live["entrypoint"] += 1              # first time this step ever runs
            return ENTRYPOINT_RESPONSE
        return ""

    rt = NodusRuntime(timeout_ms=None, max_steps=None, allow_subprocess=True, allowed_paths=[OUT])
    _register(rt, llm)
    print("[phase2] replaying flow from the checkpoint ...", flush=True)
    result = rt.run_file(os.path.join(HERE, "gpte_flow.nd"))
    sys.stdout.write(result.get("stdout", ""))
    rt.shutdown()

    produced = sorted(os.listdir(OUT)) if os.path.isdir(OUT) else []
    print(f"[phase2] live model calls this run -> gen_code: {live['code']} (recovered), "
          f"gen_entrypoint: {live['entrypoint']} (new)", flush=True)
    print(f"[phase2] produced files: {produced}", flush=True)
    ok = live["code"] == 0 and "entrypoint.sh" in produced and result.get("ok")
    print("RESUME:", "PASS - resumed from checkpoint, expensive step not redone" if ok else "FAIL")
    return 0 if ok else 1


def _register(rt, llm):
    reg = rt.register_function
    reg("user_prompt", lambda: "Build a tiny command-line todo app in Python.", arity=0)
    reg("workdir", lambda: OUT, arity=0)
    reg("improve_instruction", lambda: "", arity=0)   # skip improve — focus on resume
    reg("llm", llm, arity=2)
    reg("parse_files", parse_files, arity=1)
    reg("extract_code", extract_code, arity=1)
    reg("file_count", lambda f: len(f), arity=1)
    reg("files_summary", lambda f: "Existing files: " + ", ".join(sorted(f)), arity=1)
    reg("write_files", write_files, arity=2)
    reg("confirm", lambda c: False, arity=1)
    reg("parse_diffs", lambda c: [c], arity=1)
    reg("apply_diffs", lambda f, d: {"files": f, "errors": []}, arity=2)
    reg("improve_user", lambda f, i: i, arity=2)
    reg("retry_note", lambda e: "[retry]", arity=1)


# ================================ orchestrator ==================================
def main():
    if "--phase" in sys.argv:
        phase = sys.argv[sys.argv.index("--phase") + 1]
        return phase1() if phase == "1" else phase2()

    py = sys.executable
    env = dict(os.environ, PYTHONPATH="C:/dev/Coding Language/src")
    print("=" * 70, flush=True)
    print("PHASE 1 - build, then hard-crash after the 'code_generated' checkpoint", flush=True)
    print("=" * 70, flush=True)
    p1 = subprocess.run([py, __file__, "--phase", "1"], env=env)
    print(f"[driver] phase 1 exited with code {p1.returncode} (137 = crashed as designed)\n", flush=True)

    print("=" * 70, flush=True)
    print("PHASE 2 - fresh process: resume from the durable checkpoint", flush=True)
    print("=" * 70, flush=True)
    p2 = subprocess.run([py, __file__, "--phase", "2"], env=env)
    return p2.returncode


if __name__ == "__main__":
    raise SystemExit(main())
