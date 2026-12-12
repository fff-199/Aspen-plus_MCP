# Multi-Core Agent Routing Guide (How to Choose the Right Surface)

`aspen-auto` exposes **five complementary surfaces** backed by one shared engine so agents can both *understand* and *operate* Aspen Plus effectively:

| Surface | Best For | Example Invocation |
|---|---|---|
| **1. MCP Tools (`aspen-mcp`)** | Interactive agent reasoning, step-by-step discovery, component/schema/help lookup, property selection, preflight gating, single-model runs & diagnostics | `aspen_property_select`, `aspen_preflight_audit`, `aspen_help_search` |
| **2. MCP Resources & Prompts (`aspen://...`)** | Grounding the agent's chemical engineering mental model before planning or debugging | Read `aspen://knowledge/mental-model` & `aspen://knowledge/iron-rules` |
| **3. Python SDK (`from aspen_auto import AspenAuto`)** | High-throughput scripting: 50+ point parametric sweeps, SciPy/DE/Bayesian optimization, custom post-processing, Jupyter notebooks, plotting | `aspen = AspenAuto(); res = aspen.preflight_file(...)` |
| **4. Rich CLI (`aspen-cli`)** | Terminal agents (Codex/shell), CI/CD gates (`0/1/2` exit codes), quick ad-hoc audits and batch scripts | `aspen-cli preflight model.inp --apply-patch fixed.inp --json` |
| **5. Streamable HTTP / REST Gateway (`aspen-mcp --transport streamable-http`)** | Multi-agent orchestrators (LangGraph, n8n, web UIs, live dashboards) sharing the single serialized Aspen COM lock safely | `POST /mcp`, `GET /health` |

## Golden Rule for Agents
- **Explore, select, audit, diagnose** -> Prefer **MCP Tools + MCP Resources** (typed, compact, hard-gated).
- **Loop >10 evaluations / optimize / plot** -> Generate a short script using the **Python SDK** (reuses one warm session, avoids flooding chat context).
- **CI / shell pipelines** -> Use **`aspen-cli --json`**.

## Complete MCP Knowledge Resource Directory (12 Resources)

| URI | Backing Guide / Source | Read When... |
|---|---|---|
| `aspen://knowledge/mental-model` | `mental_model.md` | Starting any task (5-layer architecture, lifecycle, 4-layer errors) |
| `aspen://knowledge/agent-playbook` | `agent_playbook.md` | Running an unattended end-to-end 9-step simulation or encountering an unfamiliar block |
| `aspen://knowledge/iron-rules` | `iron_rules_and_dead_ends.md` | Checking the 10 COM/staging iron rules & 12 confirmed dead ends |
| `aspen://knowledge/com-tree-addressing` | `com_tree_and_addressing.md` | Reading/writing `\Data` tree paths, hidden `Input` nodes, tables, or `RSTOIC` `COEF`/`COEF1` |
| `aspen://knowledge/inp-cookbook` | `inp_sentence_cookbook.md` | Authoring or debugging `.inp` paragraphs, inline `<unit>` tags, or COM-only fields |
| `aspen://knowledge/distillation-guide` | `distillation_engineering_guide.md` | Designing/converging `RADFRAC`, PSD, double-effect columns, or diagnosing column failures |
| `aspen://knowledge/distillation-vlle-hydraulics-ratesep` | `distillation_vlle_hydraulics_ratesep.md` | Configuring 3-phase VLLE + `DECANTERS`, Bennett-83/Fair-61 tray hydraulics, or `RateSep` |
| `aspen://knowledge/property-electrolyte-guide` | `property_and_electrolyte_guide.md` | Selecting property methods (Step 2), fixing BIPs, `ELECNRTL`/`ENRTL-RK`, `K-STOIC`, or `PITZER` |
| `aspen://knowledge/reactors-solids-guide` | `reactors_and_solids_guide.md` | Modeling reactors (`RCSTR`/`RPLUG`/`RGIBBS`/LHHW), solids/PSD/`NC`, `CRUSHER`, `FLUIDBED`, `DRYER`, `CFUGE` |
| `aspen://knowledge/analysis-eo-guide` | `analysis_and_eo_guide.md` | Writing `SENSITIVITY`, `OPTIMIZATION`, `DESIGN-SPEC`, `CALCULATOR`, `CONVERGENCE`, `PROP-TABLE`, or `EO` mode |
| `aspen://knowledge/routing-guide` | `routing_guide.md` | Deciding between MCP Tools, Resources, Python SDK, Rich CLI, and HTTP Gateway |
| `aspen://knowledge/health` | *(live JSON)* | Checking live readiness of local Aspen discovery, local XML/Help/KOP caches, and stage root |
