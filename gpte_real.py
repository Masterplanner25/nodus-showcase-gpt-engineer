"""
gpte_real.py — the REAL content layer for the GPT Engineer showcase.

Swaps the mock LLM + mock parsers for:
  * a real model via **nodus-llm** (OpenAI / Anthropic / OpenAI-compat), and
  * GPT Engineer's **actual** chat_to_files / diff parsers + real preprompts.

`gpte_flow.nd` is unchanged except for `improve_app` passing files to the model
(faithful to GPT Engineer's improve). The flow calls the same host-function names;
this module provides the real implementations behind them.

Selected automatically by host.py when a provider is configured (an API key env or
a compat base URL). Returns None when no provider is set, so the keyless mock runs.

Provider selection (first match wins):
  ANTHROPIC_API_KEY  -> anthropic   (pip install anthropic)
  OPENAI_API_KEY     -> openai      (pip install openai)
  GPTE_LLM_BASE_URL  -> compat      (local/OpenAI-compatible endpoint)
Optional: GPTE_MODEL overrides the model id.
"""

import os
import re
import sys

sys.path.insert(0, r"C:\codev\gpt engineer\gpt-engineer")  # GPT Engineer's real parsers
sys.path.insert(0, r"C:\dev\nodus-llm")                     # the model layer

from gpt_engineer.core.default.paths import PREPROMPTS_PATH           # noqa: E402
from gpt_engineer.core.preprompts_holder import PrepromptsHolder      # noqa: E402
from gpt_engineer.core.chat_to_files import (                         # noqa: E402
    chat_to_files_dict,
    parse_diffs as _gpte_parse_diffs,
    apply_diffs as _gpte_apply_diffs,
)
from gpt_engineer.core.files_dict import FilesDict, file_to_lines_dict  # noqa: E402
from nodus_llm.profile import CredentialProfile                       # noqa: E402

_PP = PrepromptsHolder(PREPROMPTS_PATH).get_preprompts()


def _real_system(stub: str) -> str:
    """Map the flow's short inline system prompt to GPT Engineer's real, format-
    instructing preprompt — so the model emits exactly what the real parsers expect.
    Keys off the stub text in gpte_flow.nd, so the .nd needn't change."""
    if "senior engineer" in stub:          # code_system()
        return (_PP["roadmap"] + _PP["generate"].replace("FILE_FORMAT", _PP["file_format"])
                + "\nUseful to know:\n" + _PP["philosophy"])
    if "bash" in stub:                     # entrypoint_system()
        return _PP["entrypoint"]
    if "editing existing code" in stub:    # improve_system()
        return (_PP["roadmap"] + _PP["improve"].replace("FILE_FORMAT", _PP["file_format_diff"])
                + "\nUseful to know:\n" + _PP["philosophy"])
    return stub


def _select_profile():
    if os.environ.get("ANTHROPIC_API_KEY"):
        return CredentialProfile(id="primary", provider="anthropic",
                                 api_key=os.environ["ANTHROPIC_API_KEY"],
                                 model=os.environ.get("GPTE_MODEL", "claude-opus-4-8"))
    if os.environ.get("OPENAI_API_KEY"):
        return CredentialProfile(id="primary", provider="openai",
                                 api_key=os.environ["OPENAI_API_KEY"],
                                 model=os.environ.get("GPTE_MODEL", "gpt-4o"))
    base = os.environ.get("GPTE_LLM_BASE_URL")
    if base:
        return CredentialProfile(id="primary", provider="compat",
                                 api_key=os.environ.get("GPTE_LLM_KEY", "not-needed"),
                                 model=os.environ.get("GPTE_MODEL", "local-model"), base_url=base)
    return None


def _make_provider(profile):
    if profile.provider == "anthropic":
        from nodus_llm.providers.anthropic import AnthropicProvider
        return AnthropicProvider(profile)
    if profile.provider == "openai":
        from nodus_llm.providers.openai import OpenAIProvider
        return OpenAIProvider(profile)
    from nodus_llm.providers.compat import OpenAICompatProvider
    return OpenAICompatProvider(profile)


def build_real():
    """Return a dict of real host-function implementations, or None if no provider
    is configured (or its SDK is missing) — in which case host.py uses the mock."""
    profile = _select_profile()
    if profile is None:
        return None
    try:
        provider = _make_provider(profile)
    except ImportError as exc:
        print(f"[gpte_real] provider SDK missing -> falling back to mock: {exc}", file=sys.stderr)
        return None
    adapters = adapters_for(provider)
    adapters["provider"], adapters["model"] = profile.provider, profile.model
    return adapters


def adapters_for(provider):
    """Build the real host-function set around any object with a
    ``.chat(messages, ...) -> str`` method. Used by build_real() and by the
    real-wiring smoke test (which injects a fake provider)."""

    def llm(system: str, user: str) -> str:
        messages = [{"role": "system", "content": _real_system(system)},
                    {"role": "user", "content": user}]
        return provider.chat(messages, max_tokens=4096)

    def parse_files(chat: str) -> dict:
        return dict(chat_to_files_dict(chat))

    def extract_code(chat: str) -> str:
        matches = re.finditer(r"```\S*\n(.+?)```", chat, re.DOTALL)
        joined = "\n".join(m.group(1) for m in matches).strip()
        return joined or chat.strip()

    # Diff objects are not JSON-safe, so they can't cross the Nodus boundary.
    # parse_diffs passes the chat through; apply_diffs does parse + validate + apply
    # (a port of steps.salvage_correct_hunks).
    def parse_diffs(chat: str) -> str:
        return chat

    def apply_diffs(files: dict, chat: str) -> dict:
        fd = FilesDict(files)
        diffs = _gpte_parse_diffs(chat, diff_timeout=3)
        errors = []
        for _, diff in diffs.items():
            if not diff.is_new_file() and diff.filename_pre in fd:
                errors.extend(diff.validate_and_correct(file_to_lines_dict(fd[diff.filename_pre])))
        fd = _gpte_apply_diffs(diffs, fd)
        return {"files": dict(fd), "errors": errors}

    def improve_user(files: dict, instruction: str) -> str:
        return FilesDict(files).to_chat() + "\n\nRequest:\n" + instruction

    def file_count(files: dict) -> int:
        return len(files)

    def files_summary(files: dict) -> str:
        return "Existing files: " + ", ".join(sorted(files))

    return {
        "llm": llm, "parse_files": parse_files, "extract_code": extract_code,
        "parse_diffs": parse_diffs, "apply_diffs": apply_diffs, "improve_user": improve_user,
        "file_count": file_count, "files_summary": files_summary,
    }
