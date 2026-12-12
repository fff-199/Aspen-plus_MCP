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
