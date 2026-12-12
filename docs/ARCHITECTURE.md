# Architecture Specification — `aspen-auto`

## 1. Multi-Core Design (5 Agent Surfaces, 1 Clean-Room Engine)

1. **MCP Server (`aspen-mcp`)**: 43 typed tools across 7 domains + 12 Knowledge Resources (`aspen://knowledge/...`) + 3 chemical engineering prompts (`stdio` / `streamable-http` / `sse`).
2. **Python SDK (`from aspen_auto import AspenAuto`)**: High-bandwidth object API for code-writing agents, Jupyter, and SciPy optimization loops.
3. **Rich CLI (`aspen-cli`)**: 22 commands with dual table / `--json` terminal interface and `0/1/2` preflight exit codes.
4. **Agent Knowledge Kit (`agent_kit/`)**: 11 deep Clean-Room engineering guides covering mental model & lifecycle, 9-step playbook, COM tree & addressing, iron rules & 12 dead ends, `.inp` cookbook, distillation core, 3-phase VLLE / hydraulics / RateSep, property methods & electrolytes, reactors & solids/PSD, analysis tools & EO mode, and routing.
5. **Streamable-HTTP Gateway**: Optional `ASPEN_MCP_API_KEY` Bearer auth + `/health` & `/session/status` endpoints sharing one cross-process COM lock.

## 2. Clean-Room & Portability Architecture

- **Zero proprietary files bundled**: All core modules (`catalog`, `thermo`, `preflight`, `builder`, `runtime`, `diagnostics`, `workflows`) run completely standalone with zero external repository dependency.
- **Local XML, Help & KOP Indexers (`aspen-cli init-index`, `aspen-cli init-help`)**: Users with a licensed local Aspen Plus installation can locally index their own `Engine\Dat\*.xml` schemas into `~/.aspen_auto_cache/schema_dictionary.json`, their own built-in Help archives (MadCap Flare `Subsystems/` + CLI docs + example PDFs) into `~/.aspen_auto_cache/aspen_help.db` (SQLite FTS5), and Option Codes HTML tables into `~/.aspen_auto_cache/kop_dictionary.json`.
- **Multi-Version Registry Discovery**: Auto-detects Aspen Plus V11–V14.5 via Windows Registry (`Apwn.Document` CLSID) and selects matching pure databanks (`APV110 PURE37` .. `APV145 PURE40`).
- **Optional External KB Plugin (`ASPEN_KB_ROOT`)**: Advanced local user knowledge bases can be attached via environment variable without shipping private data in Git.

## 3. Security & Safety Invariants

1. **Pure-ASCII No-Space COM Staging**: `config.stage_root` is validated with `is_ascii_safe_path()`; user paths with spaces, Chinese characters, or `+` never reach `InitFromFile2`/`SaveAs`/`Export`.
2. **Non-Destructive Process Guard**: Existing user `AspenPlus.exe` windows are never force-killed unless `force_kill_existing=True` or `ASPEN_ALLOW_GLOBAL_KILL=1`.
3. **Zero `eval()`**: Optimization objectives are evaluated by a pure AST whitelist (`workflows/safe_expr.py`).
4. **Optional Write-Root & HTTP Auth Guards**: `ASPEN_ALLOWED_WORKDIRS` restricts file writes; non-loopback HTTP binds require `ASPEN_MCP_API_KEY`.
5. **Safe Experimentation**: `aspen_model_dossier` gives one-call panoramic visibility into unfamiliar `.bkp` files, while `snapshot` / `diff` / `rollback` make iterative COM editing reversible.
