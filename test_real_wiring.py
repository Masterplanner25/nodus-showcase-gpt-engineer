"""The real content layer, end to end through Nodus, with only the model faked.

Uses GPT Engineer's own preprompts and its chat_to_files / diff parsers. Skipped
without them: see "Real model" in the README for the install. CI installs them.
"""

import pathlib

import pytest

pytest.importorskip("gpt_engineer")
pytest.importorskip("regex")
pytest.importorskip("nodus_llm")

import gpte_real  # noqa: E402
import host  # noqa: E402
from nodus.runtime.embedding import NodusRuntime  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent


class FakeProvider:
    """Returns real GPT-Engineer-format responses, keyed by which step is calling."""

    def __init__(self):
        self.systems = []

    def chat(self, messages, **kwargs):
        self.systems.append(messages[0]["content"])
        if "Request:" in messages[-1]["content"]:    # improve: a new-file diff
            return "```diff\n--- /dev/null\n+++ notes.md\n@@ -0,0 +1,1 @@\n+# notes\n```\n"
        if len(self.systems) == 1:                   # gen_code: FILE_FORMAT
            return "main.py\n```python\nprint('hello from real parsers')\n```\n"
        return "```bash\n#!/usr/bin/env bash\npython main.py\n```\n"  # gen_entrypoint


def test_the_real_parsers_and_prompts_work_through_the_flow(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)     # keeps .nodus/ out of the checkout
    out, provider = tmp_path / "out", FakeProvider()
    rt = NodusRuntime(timeout_ms=None, max_steps=None, allowed_paths=[str(out)])
    reg = rt.register_function
    reg("user_prompt", lambda: "Build a hello script.", arity=0)
    reg("workdir", lambda: str(out), arity=0)
    reg("improve_instruction", lambda: "Add a notes file.", arity=0)
    reg("retry_note", lambda errors: "[retry] " + "; ".join(errors), arity=1)
    reg("confirm", lambda cmd: False, arity=1)
    reg("write_files", host.write_files, arity=2)
    arity = {"llm": 2, "apply_diffs": 2, "improve_user": 2}
    for name, fn in gpte_real.adapters_for(provider).items():
        reg(name, fn, arity=arity.get(name, 1))

    result = rt.run_file(str(HERE / "gpte_flow.nd"))
    rt.shutdown()

    assert result["ok"], result["error"]
    assert sorted(p.name for p in out.iterdir()) == ["entrypoint.sh", "main.py", "notes.md"]
    assert "hello from real parsers" in (out / "main.py").read_text(encoding="utf-8")
    assert len(provider.systems[0]) > 500   # GPT Engineer's preprompt, not the flow's one-liner
