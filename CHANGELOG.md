# Changelog

## v1.0.0 (2026-12-12)
- Initial Clean-Room open-source release of `aspen-auto` (multi-core Aspen Plus V11-V14.5 agent automation platform).
- Five complementary surfaces: 43-tool / 9-resource MCP Server (`stdio` / `streamable-http` / `sse`), Python SDK, 22-command Rich CLI, 8-guide Clean-Room Agent Knowledge Kit, and authenticated HTTP Health/Session gateway.
- Zero-dependency standalone core: Registry auto-discovery, local XML & Help FTS5 indexers (`aspen-cli init-index`, `aspen-cli init-help`), 80-OptionSet thermo catalog, 60-block recipe catalog, 22-model KOP dictionary, 181-species handbook, 5-domain Step 5.5 preflight guardrail, 25-block Flowsheet IR compiler + Verbatim reaction pruner, non-destructive STA COM runtime, COM 2041 parse bisector, one-call `aspen_model_dossier`, snapshot/diff/rollback, Mass/Atom/Energy verifier, AST-safe DE optimizer, and Step 9 delivery packager.
- Cross-platform CI test suite powered by in-memory `FakeApwnDocument` Mock COM.
