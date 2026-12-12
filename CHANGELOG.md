# Changelog

## v1.0.0 (2026-12-12)
- Initial Clean-Room open-source release of `aspen-auto` (multi-core Aspen Plus V11-V14.5 agent automation platform).
- Five complementary surfaces: 43-tool MCP Server (`stdio` / `streamable-http` / `sse`), Python SDK, 21-command Rich CLI, Agent Knowledge Kit, and authenticated HTTP Health/Session gateway.
- Zero-dependency standalone core: Registry auto-discovery, local XML schema indexer (`aspen-cli init-index`), standalone thermo selector, 5-domain Step 5.5 preflight guardrail, 25-block Flowsheet IR compiler + Verbatim reaction pruner, non-destructive STA COM runtime, COM 2041 parse bisector, one-call `aspen_model_dossier`, snapshot/diff/rollback, Mass/Atom/Energy verifier, AST-safe DE optimizer, and Step 9 delivery packager.
- Cross-platform CI test suite powered by in-memory `FakeApwnDocument` Mock COM.
