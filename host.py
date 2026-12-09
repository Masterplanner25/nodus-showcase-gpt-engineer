"""
host.py — the embedding harness for gpte_flow.nd.

This is the *content/IO* layer GPT Engineer keeps in Python; Nodus owns the flow.
It registers the host functions gpte_flow.nd calls, then runs the flow on a
NodusRuntime. A deterministic MOCK LLM is used by default so the demo runs with
no API key and produces the same output every time. To use a real model, see
`make_llm()` and the README (wire nodus-llm).

Run:
    pip install -r requirements.txt
    python host.py

Env knobs:
    GPTE_PROMPT   = the build prompt           (default: a tiny Python todo CLI)
    GPTE_IMPROVE  = the improve instruction     (default: add a docstring)
    GPTE_EXECUTE  = "1" to run the generated entrypoint with your own permissions,
                    unsandboxed (default: off — the human gate declines)
"""

import os
import sys

from nodus.runtime.embedding import NodusRuntime

HERE = os.path.dirname(os.path.abspath(__file__))
OUTPUT_DIR = os.path.join(HERE, "output")

PROMPT = os.environ.get("GPTE_PROMPT", "Build a tiny command-line todo app in Python.")
IMPROVE = os.environ.get("GPTE_IMPROVE", "Add a module docstring to main.py.")
EXECUTE = os.environ.get("GPTE_EXECUTE") == "1"
PROVIDER_KEYS = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GPTE_LLM_BASE_URL")


# ---------------------------------------------------------------------------
# Mock LLM — deterministic, no API key. Paired with the parsers below.
# ---------------------------------------------------------------------------
def make_llm():
    def llm(system: str, user: str) -> str:
        if "senior engineer" in system:
            return (
                "FILE: main.py\n<<<\n"
                "def add(task, tasks):\n    tasks.append(task)\n    return tasks\n\n"
                "def main():\n    tasks = []\n    add('demo', tasks)\n    print(tasks)\n\n"
                "if __name__ == '__main__':\n    main()\n>>>\n"
                "FILE: README.md\n<<<\n# Todo\nA tiny todo CLI.\n>>>\n"
            )
        if "bash script" in system:
            return "<<<\n#!/usr/bin/env bash\npython3 main.py\n>>>\n"
        # improve_system: first call emits a diff that won't apply; retry fixes it.
        if "[retry]" in user:
            return "DIFF ok main.py: insert-docstring"
        return "DIFF bad main.py: target-not-found"

    return llm


# ---------------------------------------------------------------------------
# Content parsers (the FilesDict / diff convention — app-level, not runtime).
# ---------------------------------------------------------------------------
def parse_files(chat: str) -> dict:
    files, blocks = {}, chat.split("FILE: ")
    for block in blocks:
        block = block.strip()
        if not block or "<<<" not in block:
            continue
        name, rest = block.split("\n", 1)
        body = rest.split("<<<", 1)[1].split(">>>", 1)[0].strip("\n")
        files[name.strip()] = body
    return files


def extract_code(chat: str) -> str:
    if "<<<" in chat:
        return chat.split("<<<", 1)[1].split(">>>", 1)[0].strip("\n")
    return chat.strip()


def file_count(files: dict) -> int:
    return len(files)


def files_summary(files: dict) -> str:
    return "Existing files: " + ", ".join(sorted(files))


# Diff layer. apply_diffs is stateful so the first improve attempt fails format
# validation (1 error) and the retry succeeds — exercising the bounded loop.
class DiffEngine:
    def __init__(self):
        self.attempt = 0

    def parse_diffs(self, chat: str) -> list:
        return [chat]

    def apply_diffs(self, files: dict, diffs: list):
        self.attempt += 1
        text = diffs[0] if diffs else ""
        if text.startswith("DIFF ok") and "main.py" in files:
            files = dict(files)
            files["main.py"] = '"""A tiny todo CLI."""\n' + files["main.py"]
            return {"files": files, "errors": []}
        return {"files": files, "errors": ["diff did not match code at main.py"]}

    def retry_note(self, errors: list) -> str:
        return "[retry] previous diffs failed: " + "; ".join(errors)


def write_files(workdir: str, files: dict) -> int:
    # The names come from the model, and this is Python, so the runtime's
    # allowed_paths does not apply. Check every name before writing any file.
    root = os.path.realpath(workdir)
    paths = {name: os.path.realpath(os.path.join(root, name)) for name in files}
    for name, path in paths.items():
        if not path.startswith(root + os.sep):
            raise ValueError(f"refusing to write outside {workdir}: {name!r}")
    os.makedirs(root, exist_ok=True)
    for name, body in files.items():
        os.makedirs(os.path.dirname(paths[name]), exist_ok=True)
        with open(paths[name], "w", encoding="utf-8") as fh:
            fh.write(body)
    return len(files)


def confirm(command: str) -> bool:
    decision = EXECUTE
    print(f"[human gate] execute `{command}` ? -> {'yes' if decision else 'no (declined)'}")
    return decision


def improve_user_mock(files: dict, instruction: str) -> str:
    # The mock LLM ignores files; the [retry] marker drives the bounded loop.
    return instruction


# ---------------------------------------------------------------------------
# Wire it up and run the flow.
# ---------------------------------------------------------------------------
def main() -> int:
    diff = DiffEngine()
    rt = NodusRuntime(
        timeout_ms=None,        # long-lived embedder, not `nodus run` (EMBED-001)
        max_steps=None,
        allow_subprocess=EXECUTE,
        allowed_paths=[OUTPUT_DIR],
    )

    # Select REAL (nodus-llm + GPT Engineer's real parsers) unless GPTE_MOCK=1.
    real = None
    if os.environ.get("GPTE_MOCK") != "1" and any(os.environ.get(k) for k in PROVIDER_KEYS):
        try:
            import gpte_real
            real = gpte_real.build_real()
        except ImportError as exc:
            print(f"[host] real-model packages missing -> using the mock: {exc}", file=sys.stderr)
    mode = f"REAL ({real['provider']}:{real['model']})" if real else "MOCK (no API key)"
    print(f"[mode] {mode}")

    reg = rt.register_function
    reg("user_prompt", lambda: PROMPT, arity=0)
    reg("workdir", lambda: OUTPUT_DIR, arity=0)
    reg("improve_instruction", lambda: IMPROVE, arity=0)
    reg("write_files", write_files, arity=2)
    reg("confirm", confirm, arity=1)
    reg("retry_note", diff.retry_note, arity=1)

    if real:
        reg("llm", real["llm"], arity=2)
        reg("parse_files", real["parse_files"], arity=1)
        reg("extract_code", real["extract_code"], arity=1)
        reg("file_count", real["file_count"], arity=1)
        reg("files_summary", real["files_summary"], arity=1)
        reg("parse_diffs", real["parse_diffs"], arity=1)
        reg("apply_diffs", real["apply_diffs"], arity=2)
        reg("improve_user", real["improve_user"], arity=2)
    else:
        reg("llm", make_llm(), arity=2)
        reg("parse_files", parse_files, arity=1)
        reg("extract_code", extract_code, arity=1)
        reg("file_count", file_count, arity=1)
        reg("files_summary", files_summary, arity=1)
        reg("parse_diffs", diff.parse_diffs, arity=1)
        reg("apply_diffs", diff.apply_diffs, arity=2)
        reg("improve_user", improve_user_mock, arity=2)

    result = rt.run_file(os.path.join(HERE, "gpte_flow.nd"))
    rt.shutdown()

    # The runtime captures the flow's stdout; echo it so the narration shows.
    sys.stdout.write(result.get("stdout", ""))
    if result.get("stderr"):
        sys.stderr.write(result["stderr"])

    if not result.get("ok", False):
        print("FLOW ERROR:", result.get("error"), file=sys.stderr)
        return 1
    print(f"\nOK. Inspect generated files in: {OUTPUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
