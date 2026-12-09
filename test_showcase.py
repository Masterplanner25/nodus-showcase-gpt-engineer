"""The README's claims, checked by running the demo. Needs no API key."""

import os
import pathlib
import shutil
import subprocess
import sys

import pytest

import host

HERE = pathlib.Path(__file__).resolve().parent
KEYS = ("GPTE_MOCK", "GPTE_EXECUTE", "GPTE_PROMPT", "GPTE_IMPROVE", *host.PROVIDER_KEYS)
# A shell is needed to run the generated entrypoint, and python3 is what it calls.
CAN_EXECUTE = os.name == "posix" and shutil.which("bash") and shutil.which("python3")


@pytest.fixture
def run(tmp_path):
    """Run a script from a copy, so what it writes is this run's and not a leftover.

    The folder name has a space in it on purpose.
    """
    work = tmp_path / "a copy"
    work.mkdir()
    for src in [*HERE.glob("*.py"), *HERE.glob("*.nd")]:
        shutil.copy(src, work)

    def go(script, *, block=(), **env):
        # `block` makes a module unimportable, as if it were not installed.
        for name in block:
            (work / f"{name}.py").write_text(f"raise ImportError({name!r})")
        clean = {k: v for k, v in os.environ.items() if k not in KEYS}
        proc = subprocess.run(
            [sys.executable, script], cwd=work, timeout=120, capture_output=True,
            text=True, encoding="utf-8", env={**clean, "PYTHONIOENCODING": "utf-8", **env},
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        return proc, work

    return go


def test_the_build_prints_what_the_readme_shows(run):
    proc, work = run("host.py")
    for line in (
        "[mode] MOCK (no API key)",
        "[human gate] execute `bash entrypoint.sh` ? -> no (declined)",
        'init: {"gen_code": 2, "gen_entrypoint": "entrypoint.sh", "execute": "skipped"} step(s), [] failed',
        "improve: 1 refinement pass(es), 0 error(s) left",
        "wrote 3 file(s) to ",
    ):
        assert line in proc.stdout
    assert sorted(p.name for p in (work / "output").iterdir()) == ["README.md", "entrypoint.sh", "main.py"]
    # The improve loop's retry is what adds the docstring.
    assert (work / "output" / "main.py").read_text(encoding="utf-8").startswith('"""A tiny todo CLI."""')


@pytest.mark.skipif(not CAN_EXECUTE, reason="needs a POSIX shell")
def test_the_human_gate_can_run_the_entrypoint(run):
    proc, _ = run("host.py", GPTE_EXECUTE="1")
    assert "? -> yes" in proc.stdout
    assert '"execute": 0}' in proc.stdout


def test_a_crashed_build_resumes_without_redoing_the_finished_step(run):
    proc, work = run("resume_demo.py")
    for line in (
        "[driver] phase 1 exited with code 137",
        "checkpoints=['code_generated']",
        "restored std:memory: keys=['code_log', 'files']",
        "'gen_code': 'completed', 'gen_entrypoint': 'completed', 'execute': 'completed'",
        "model calls this run: gen_code 0 (already done), gen_entrypoint 1 (new)",
        "RESUME: PASS",
    ):
        assert line in proc.stdout
    assert "tasks.append(task)" in (work / "output_resume" / "main.py").read_text(encoding="utf-8")


@pytest.mark.parametrize("name", ["../escaped.txt", "a/../../escaped.txt", "/escaped.txt", "", "."])
def test_a_file_name_cannot_leave_the_output_folder(tmp_path, name):
    # Names come from model output.
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="refusing to write outside"):
        host.write_files(str(out), {"fine.txt": "x", name: "x"})
    assert not out.exists()                             # checked before anything is written
    assert not (tmp_path / "escaped.txt").exists()


def test_files_in_subfolders_are_written(tmp_path):
    assert host.write_files(str(tmp_path), {"pkg/mod.py": "x"}) == 1
    assert (tmp_path / "pkg" / "mod.py").read_text() == "x"


def test_a_key_without_the_real_model_packages_means_the_mock(run):
    proc, _ = run("host.py", block=["gpt_engineer"], ANTHROPIC_API_KEY="x")
    assert "[mode] MOCK (no API key)" in proc.stdout
    assert "real-model packages missing" in proc.stderr


@pytest.mark.parametrize("src", sorted(p for p in HERE.glob("*.py") if not p.name.startswith("test_")),
                         ids=lambda p: p.name)
def test_imports_do_not_depend_on_one_machine(src):
    # The demo once put C:/dev checkouts on sys.path, so it ran on one machine only.
    assert "sys.path" not in src.read_text(encoding="utf-8")
