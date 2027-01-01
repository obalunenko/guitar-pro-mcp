# Guitar Pro MCP contributor guide

This repository implements an MCP stdio server for editing local scores. The running MCP installation may point to a different revision. Test the checkout you are changing.

## Start here

- Read [README.md](README.md) for public tool contracts. Check `git status -sb` and `git log -1 --oneline` before editing. Preserve unrelated work.
- For the v0.3.0 native compatibility work, follow [the handoff](docs/v0.3.0-native-handoff.md). It contains the outstanding bugs, acceptance criteria and a reproducible GP8 check.
- Check the actual PR base and head before publishing. This project normally targets `develop` for feature work and promotes `develop` to `main` separately. A matching version tag triggers publication. Keep releases and changes to the installed server separate from development.

## Code map

| Area | Entry points and behavior |
| --- | --- |
| MCP | `guitar_pro_stdio.py` → `src/run_mcp_server.py` → `src/mcp_tools.py`. Keep stdout exclusively for JSON-RPC. Register changes in the appropriate module. |
| GP3–5 | `src/controllers/guitar_pro/`, `src/editor.py`. One mutable PyGuitarPro song per server. Validate an entire import before replacing the current song. |
| GP8 | `src/gp8.py`, `src/gp8_project.py`, `src/score_ops.py`. Native .gp is a ZIP containing Content/score.gpif. References can be shared across measures. Clone before editing and keep live IDs stable. |
| Sound and audio | `src/rse.py`, `src/rse_engine.py`, `src/media.py`, `src/audio_analysis.py`. RSE is native to Guitar Pro. SoundFont preview and alphaTab playback are separate checks. |
| Import and export | `src/formats.py`, `src/interchange.py`, `src/project_io.py`, `src/gp_backend/`. MIDI import targets the legacy session. Native conversion and preview use Node. |
| Practice and history | `src/positions.py`, `src/fretboard.py`, `src/practice.py`, `src/history.py`. Compare reports musical changes. Undo/redo uses exact byte hashes and snapshots. |

## Invariants

- Tool indexes for tracks, measures, voices and beats start at zero. String numbers start at one, highest string first for standard guitar. GPIF stores a reversed zero-based string index. Use the existing conversion helpers.
- For native writes use `staged` or `write_project` in `src/project_io.py`. Verify a new destination before publication. Preserve unrelated ZIP entries, embedded audio, CDATA, automation order and tie chains.
- Keep existing tool names, defaults and response shapes compatible. Test both an expected failure and a successful edit. Check the reason for a failure and verify no partial output was published.
- Work with synthetic fixtures and fresh output paths. Keep personal scores, recordings, local templates, snapshots and credentials out of Git. History snapshots may include the entire backing track.

## Setup and verification

From the repository root, use the existing environment when available. For a fresh checkout use Python 3.12, uv and Node 22 with npm. Check [.github/workflows/ci.yml](.github/workflows/ci.yml) for current pins.

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e . -r requirements-analysis.txt 'mcp==2.4.1' 'ruff==0.11.12' 'coverage>=7.6,<8'
npm ci --prefix src/gp_backend --ignore-scripts --no-fund --no-audit
```

Isolate local history and plotting caches before testing. These commands run in the same shell.

```sh
scratch=$(mktemp -d)
export GP_MCP_HOME="$scratch/state" MPLCONFIGDIR="$scratch/mpl"
unset GP8_TEMPLATE TEST_GP8
.venv/bin/python -m unittest tests.test_formats tests.test_history tests.test_stdio -v
task test
git diff --check
```

Without Task, run `python3 scripts/install.py test`. This runs unittest discovery and `verify.py` with alphaTab enabled. For direct integration diagnostics use `TEST_ALPHATAB=1 .venv/bin/python verify.py`. Run both Ruff selectors from CI. For a new tool, update the registry expectations in `verify.py` and `tests/test_stdio.py` and make an actual MCP call in at least one suite. A tool count alone does not establish coverage.

`task install`, `task update` and `task rollback` change the user's Codex registration. In particular, update installs origin/develop. They are unnecessary for testing a feature branch.

## Reporting

Describe what changed, the checks run and any skipped verification. Distinguish Python round trips, alphaTab checks and tests performed in Guitar Pro itself. For native acceptance record the application version and build, what was heard or observed, and the comparison after Save As. Leave the user's open files and playback preferences as found.
