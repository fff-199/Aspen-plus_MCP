# Security Policy

## Reporting a Vulnerability
Please report security issues privately via GitHub Security Advisories rather than opening a public issue.

## Built-In Security Guardrails
- **No `eval()`**: All user/agent objective expressions in `warm_optimize_de` are evaluated strictly via an AST arithmetic whitelist (`aspen_auto/workflows/safe_expr.py`).
- **Non-Destructive Process Protection**: `AspenRuntimeManager` refuses to force-kill pre-existing `AspenPlus.exe` GUI windows by default to protect unsaved work (`ASPEN_ALLOW_GLOBAL_KILL=0`).
- **HTTP Transport Authentication**: Non-loopback bindings (`--host 0.0.0.0`) are refused unless `ASPEN_MCP_API_KEY` is configured for Bearer token verification.
- **Optional File Write Sandbox**: Set `ASPEN_ALLOWED_WORKDIRS` to restrict all `.inp`/`.bkp`/`.rep`/Excel export destinations to approved workspace folders.
