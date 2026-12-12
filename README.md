# aspen-auto (Aspen Plus Multi-Core Agent Automation Platform)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![CI](https://github.com/fff-199/Aspen-plus_MCP/actions/workflows/ci.yml/badge.svg)](https://github.com/fff-199/Aspen-plus_MCP/actions/workflows/ci.yml)

[English](README.md) | [简体中文](README.zh-CN.md)

> **Disclaimer / Trademark Notice**: `aspen-auto` is an independent open-source automation project and is **not affiliated with, endorsed by, or sponsored by Aspen Technology, Inc.** "Aspen Plus" is a registered trademark of Aspen Technology, Inc. Live simulation execution requires a valid local installation and license of Aspen Plus on Windows. This repository ships **no proprietary Aspen Plus binaries, help corpora, databanks, or example `.bkp` files**.

---

## Why `aspen-auto`?

Driving Aspen Plus reliably from AI agents fails for predictable engineering reasons:
- **Silent physical failures (`PER_ERROR = 0` yet wrong physics)**: missing binary interaction parameters under `NOASPENPCD`, `WILSON` on LLE/VLLE, `ENRTL-RK` without `GMENCC`, `CASE-STUDY` dead contracts, unattached `FLUIDBED` reactions, or checking total-mole balance on reactive systems.
- **Fragile COM automation**: `COM Error 2038` on paths containing spaces/non-ASCII characters, STA apartment threading crashes under async MCP servers, zombie process locks, or accidentally force-killing a user's open unsaved GUI model.
- **Hand-written `.inp` syntax traps**: underscores `_` in IDs, `IN-UNITS ENG` flashing liquids, `CALCULATOR` Fortran column-7 misalignment, `Export(4)` `PROP-TABLE PURE-*` blocking `Run2()`, and COM-only fields (`RCSTR PHASE='L'`, Pitzer `GMPTPS` `InsertRow`).

`aspen-auto` solves all of these in **one Clean-Room engine exposed through five complementary agent surfaces**:

1. **MCP Server (`aspen-mcp`)**: **43 high-cohesion tools**, **12 knowledge resources (`aspen://knowledge/...`)**, and **3 chemical engineering prompts** over `stdio`, `streamable-http`, or `sse`.
2. **Python SDK (`from aspen_auto import AspenAuto`)**: High-bandwidth typed Python API for code-writing agents, Jupyter notebooks, and SciPy/DE/Bayesian optimization loops.
3. **Rich CLI (`aspen-cli`)**: **22 commands** with dual human-table / `--json` output and strict `0/1/2` preflight exit codes for terminal agents and CI pipelines.
4. **Agent Knowledge Kit (`agent_kit/`)**: **11 deep Clean-Room engineering guides** covering mental model & lifecycle, 9-step agent playbook, COM `\Data` tree & addressing, 10 iron rules & 12 dead ends, `.inp` cookbook, distillation core, 3-phase VLLE / hydraulics / RateSep, property methods & electrolytes, reactors & solids/PSD, analysis tools & EO mode, and multi-core routing.
5. **Streamable-HTTP / Health Gateway**: `GET /health` & `GET /session/status` with optional Bearer token auth (`ASPEN_MCP_API_KEY`) so multiple orchestrators safely share one serialized COM lock.

---

## Key Capabilities

- **Zero-Dependency Standalone Core (Windows / Linux / macOS)**:
  - Runs offline preflight (36 rules across 5 domains), Flowsheet IR compilation (25 core blocks), built-in catalog lookup (181 public species, 80 OptionSets, **76 unit block recipes covering all 74 standard Aspen blocks**, 22 core KOP models, 31 core schema variables), `.rep` diagnostics, conservation checks, and full Mock COM tests even without Aspen Plus installed.
  - Auto-discovers local Aspen Plus **V11 / V12 / V12.1 / V14 / V14.5** on Windows via Registry (`Apwn.Document` CLSID) and dynamically maps default databanks (`APV110 PURE37` .. `APV145 PURE40`).
  - `aspen-cli init-index`: Scans *your own* locally licensed `Engine\Dat\*.xml` files (blocks + non-block schemas) into `~/.aspen_auto_cache/schema_dictionary.json`.
  - `aspen-cli init-help`: Indexes *your own* locally licensed Aspen Plus Help archives (MadCap Flare `Subsystems/` + CLI docs + example PDFs) into `~/.aspen_auto_cache/aspen_help.db` (SQLite FTS5, ~9,900 topics / 118 subsystems on V14) AND locally decodes Option Codes tables into `~/.aspen_auto_cache/kop_dictionary.json` (~97+ KOP models) — zero proprietary docs are bundled in Git.
- **Declarative Flowsheet IR Compiler & Verbatim Template Surgeon**:
  - Strict Pydantic v2 schema covering **25 core blocks** + **6 analysis objects** (`SENSITIVITY` incl. multi-VARY Cartesian grid, `DESIGN-SPEC`, `OPTIMIZATION`, `CALCULATOR` with auto column-7 Fortran, `CONVERGENCE/TEAR`, `PROP-TABLE`) + automatic `com_patch_plan` + pre-emit reaction element-balance validation.
  - Verbatim LHHW/reaction pruner preserves untouched lines byte-for-byte.
- **Step 5.5 Five-Domain Preflight Gate**:
  - Audits `syntax` + `prop` + `elec` + `reactor` + `solids` before opening/running, blocking Layer-4 silent failures.
- **Safe Single-Instance STA COM Runtime**:
  - Dedicated STA COM worker thread + cross-process file lock + pure-ASCII staging sandbox (transparently supports Chinese/spaced export paths).
  - **Non-destructive process guard**: refuses to kill an existing user `AspenPlus.exe` GUI window unless explicitly authorized (`force_kill_existing=True` or `ASPEN_ALLOW_GLOBAL_KILL=1`).
  - **COM 2041 Binary-Search Parse Bisector** (`aspen_inp_bisect`).
  - **One-Call Model Dossier** (`aspen_model_dossier`) + **Snapshot / Diff / Rollback** (`aspen_session_snapshot`, `aspen_session_diff`, `aspen_session_rollback`) for safely taking over unfamiliar complex `.bkp` files.
- **Independent Physical Closure & Column Diagnostics**:
  - Universal stream/block/profile extractors (correctly distinguishing substream & stage table nodes from scalar leaves).
  - Independent **Mass + Element/Atom (reactive/RGibbs-safe) + SI Energy (Watts)** balance verifier.
  - Published-literature RadFrac, Bennett-83 / Fair-61 hydraulics, VLLE, and RateSep diagnostics.
- **Autonomous Workflows & Step 9 Delivery**:
  - `build_and_run` (≤3-round fault repair loop), empirical kinetics calibration & RCSTR sizing, warm-session parametric sweep & SciPy Differential Evolution (AST-whitelisted objective evaluator, JSONL checkpoint/resume), and Step 9 packager (`.bkp`, clean `.inp`, `.rep`, CSVs, multi-sheet Excel, and `AUDIT_AND_ASSUMPTIONS_DOSSIER.md`).

---

## Quick Start

```bash
# Install from source (add [com] on Windows for pywin32)
pip install -e ".[dev]"
# On Windows with Aspen Plus:
pip install -e ".[com,dev]"

# 1. Check environment & auto-discovered Aspen Plus version
aspen-cli health

# 2. (Optional, Windows with Aspen Plus) Index your local Engine\Dat\*.xml variables and Help FTS5 corpus
aspen-cli init-index
aspen-cli init-help

# 3. Try the offline quickstart (works on any OS)
python examples/02_sdk_offline_quickstart.py

# 4. Run the MCP server (stdio for Antigravity / Claude / Cursor / Codex)
aspen-mcp

# 5. Or run over Streamable HTTP (loopback by default; set ASPEN_MCP_API_KEY for remote bind)
aspen-mcp --transport streamable-http --host 127.0.0.1 --port 8765

# 6. Run the cross-platform test suite (uses FakeApwnDocument Mock COM, 0 Aspen required)
pytest -m "not live_com" -v
```

### MCP Client Configuration

See [`examples/mcp_config.example.json`](examples/mcp_config.example.json):

```json
{
  "mcpServers": {
    "aspen-plus": {
      "command": "python",
      "args": ["-m", "aspen_auto.mcp_server", "--transport", "stdio"],
      "env": {
        "ASPEN_ALLOW_GLOBAL_KILL": "0"
      }
    }
  }
}
```

## Security & Environment Variables

| Variable | Default | Purpose |
|---|---|---|
| `ASPEN_PLUS_ROOT` | Auto-detected via Registry | Override local Aspen Plus installation path |
| `ASPEN_VERSION` | Auto-detected (e.g. `14.0`) | Select default databank (`11.0`/`12.0`/`12.1`/`14.0`/`14.5`) |
| `ASPEN_STAGE_ROOT` | `%TEMP%\aspen_auto_stage` | Pure-ASCII no-space COM staging directory |
| `ASPEN_ALLOW_GLOBAL_KILL` | `0` | Must be `1` to allow force-killing pre-existing `AspenPlus.exe` windows |
| `ASPEN_ALLOWED_WORKDIRS` | *(unrestricted)* | Optional `;` / `:` separated directory whitelist for file exports |
| `ASPEN_MCP_API_KEY` | *(unset)* | Optional Bearer token for HTTP/SSE transport (required for non-loopback bind) |
| `ASPEN_KB_ROOT` | *(unset)* | Optional local external knowledge-base extension directory |

## License

Licensed under the [MIT License](LICENSE).
