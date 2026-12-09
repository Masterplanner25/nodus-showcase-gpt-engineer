# Contributing to nodus-showcase-gpt-engineer

This is a demo, not a package: nothing is released, so there is no version and no
changelog.

## Setup

Python 3.10 or newer.

```bash
git clone https://github.com/Masterplanner25/nodus-showcase-gpt-engineer.git
cd nodus-showcase-gpt-engineer
pip install -r requirements.txt pytest ruff==0.17.6
```

## Testing

```bash
pytest -q -rs
ruff check --select E4,E7,E9,F .
```

`test_showcase.py` runs both demos for real with the mock model, the crash and resume
included, and checks the output the README shows. It needs no API key.
`test_real_wiring.py` skips unless the README's real-model packages are installed, and
one test skips on Windows. CI runs everything.

## Rules worth knowing first

- **Nodus owns the flow, the host owns the content.** That split is the point of the
  demo; see "Scope to preserve" in `NEXT_STEPS.md`.
- **Keep `gpte_flow.nd`'s driver in `fn main()`.** At the top level, a crashed run cannot
  be resumed.
- **Treat everything from the model as untrusted.** A file name goes through
  `write_files`, which refuses one that would leave the output folder.
- **Import from PyPI.** Never put a local checkout on `sys.path`: the demo once did, and
  it ran on one machine only. A test checks this.
- **Do not cap nodus-lang.** CI finds a release that breaks the demo.
- **If you change what a demo prints, change the README too**, then the test.

## Submitting changes

`master` is protected: every change, the maintainer's included, goes through a pull
request, and nothing merges until the `test` check passes on a branch up to date with
`master`.

1. Create a branch from `master` (or from a fork).
2. Add a test for any new behaviour.
3. Run the tests and ruff.
4. Open a pull request saying what changes and why.

## Security

Report vulnerabilities privately; see [SECURITY.md](SECURITY.md).
