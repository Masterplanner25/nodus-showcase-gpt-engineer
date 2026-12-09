# Security Policy

## Supported versions

Only the current `master`. This is a demo with no releases.

## Before reporting: what is by design

- **`GPTE_EXECUTE=1` runs the generated code with your own permissions, unsandboxed.**
  With a real model, that is code a model just wrote. It is off by default; use a
  container or a throwaway machine if you turn it on.
- **Prompts and generated files go to the model provider you configure**, and
  `.nodus/` and `.resume/` keep copies of them on disk.

Model output making the demo write outside its output folder, or run anything without
`GPTE_EXECUTE=1`, is a vulnerability: please report it.

## Reporting a vulnerability

Please **do not** open a public GitHub issue. Use
[private vulnerability reporting](https://github.com/Masterplanner25/nodus-showcase-gpt-engineer/security/advisories/new).

Include a description, steps to reproduce, and the potential impact.

A vulnerability in [Nodus](https://github.com/Masterplanner25/Nodus) or
[nodus-llm](https://github.com/Masterplanner25/nodus-llm) belongs to that repository.
