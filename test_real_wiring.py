"""
test_real_wiring.py — prove the REAL path works end-to-end through Nodus without
a paid API. Injects a fake provider that returns genuine GPT-Engineer-format
output; everything else is the real path: real preprompts, real chat_to_files /
diff parsers, and the unchanged gpte_flow.nd.

    PYTHONPATH="C:/dev/Coding Language/src" "C:/dev/Coding Language/.venv/Scripts/python.exe" test_real_wiring.py
"""

import os
import sys

sys.path.insert(0, "C:/dev/Coding Language/src")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from nodus.runtime.embedding import NodusRuntime  # noqa: E402
import gpte_real  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "output_realtest")


class FakeProvider:
    """Returns real GPT-Engineer-format responses, keyed by which step is calling."""
    def __init__(self):
        self.code_done = False

    def chat(self, messages, **kwargs):
        user = messages[-1]["content"]
        if "Request:" in user:                       # improve step -> a new-file diff
            return "```diff\n--- /dev/null\n+++ notes.md\n@@ -0,0 +1,1 @@\n+# notes\n```\n"
        if not self.code_done:                       # gen_code -> FILE_FORMAT response
            self.code_done = True
            return "main.py\n```python\nprint('hello from real parsers')\n```\n"
        return "```bash\n#!/usr/bin/env bash\npython main.py\n```\n"  # gen_entrypoint


def main() -> int:
    adapters = gpte_real.adapters_for(FakeProvider())  # the REAL content layer

    rt = NodusRuntime(timeout_ms=None, max_steps=None, allowed_paths=[OUT])
    reg = rt.register_function
    reg("user_prompt", lambda: "Build a hello script.", arity=0)
    reg("workdir", lambda: OUT, arity=0)
    reg("improve_instruction", lambda: "Add a notes file.", arity=0)
    reg("retry_note", lambda errors: "[retry] " + "; ".join(errors), arity=1)
    reg("confirm", lambda cmd: False, arity=1)

    def write_files(workdir, files):
        os.makedirs(workdir, exist_ok=True)
        for name, body in files.items():
            with open(os.path.join(workdir, name), "w", encoding="utf-8") as fh:
                fh.write(body)
        return len(files)
    reg("write_files", write_files, arity=2)

    reg("llm", adapters["llm"], arity=2)
    reg("parse_files", adapters["parse_files"], arity=1)
    reg("extract_code", adapters["extract_code"], arity=1)
    reg("file_count", adapters["file_count"], arity=1)
    reg("files_summary", adapters["files_summary"], arity=1)
    reg("parse_diffs", adapters["parse_diffs"], arity=1)
    reg("apply_diffs", adapters["apply_diffs"], arity=2)
    reg("improve_user", adapters["improve_user"], arity=2)

    result = rt.run_file(os.path.join(HERE, "gpte_flow.nd"))
    rt.shutdown()
    sys.stdout.write(result.get("stdout", ""))
    if not result.get("ok"):
        print("FAIL:", result.get("error"), file=sys.stderr)
        return 1

    produced = sorted(os.listdir(OUT)) if os.path.isdir(OUT) else []
    print("produced files:", produced)
    ok = "main.py" in produced and "entrypoint.sh" in produced and "notes.md" in produced
    print("REAL WIRING:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
