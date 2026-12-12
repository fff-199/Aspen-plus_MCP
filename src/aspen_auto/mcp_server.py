"""Multi-transport MCP Server (Core 1) + HTTP Health/Session Gateway (Core 5) for Aspen Plus V14."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from starlette.requests import Request
from starlette.responses import JSONResponse

from .sdk import AspenAuto

SERVER_INSTRUCTIONS = (
    "Aspen Plus multi-core automation server with Clean-Room engineering playbooks, Step 5.5 preflight guardrails, "
    "and safe single-instance COM automation. "
    "Read aspen://knowledge/mental-model, aspen://knowledge/agent-playbook, and aspen://knowledge/iron-rules before designing or debugging models. "
    "Always resolve components, confirm property method choice with the user (Step 2), pass "
    "aspen_preflight_audit (Step 5.5) before running any simulation to eliminate Layer-4 silent physical failures, "
    "and verify physical closure via aspen_balance_verify after every run."
)

mcp = MCPServer("aspen-plus", instructions=SERVER_INSTRUCTIONS)
_ENGINE: AspenAuto | None = None


def get_engine() -> AspenAuto:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = AspenAuto()
    return _ENGINE


def _read_kit_file(filename: str) -> str:
    p = get_engine().config.agent_kit_dir / filename
    if not p.exists():
        return f"Knowledge file missing: {p}"
    return p.read_text(encoding="utf-8")


# ======================================================================
# Custom HTTP Routes (Core 5: Health & Live Session Telemetry)
# ======================================================================
def _check_http_auth(request: Request) -> JSONResponse | None:
    api_key = get_engine().config.mcp_api_key
    if not api_key:
        return None
    auth = request.headers.get("authorization", "")
    if auth != f"Bearer {api_key}":
        return JSONResponse({"error": "Unauthorized: invalid or missing Bearer token."}, status_code=401)
    return None


@mcp.custom_route("/health", methods=["GET"])
async def http_health(request: Request) -> JSONResponse:
    denied = _check_http_auth(request)
    if denied is not None:
        return denied
    return JSONResponse(get_engine().health())


@mcp.custom_route("/session/status", methods=["GET"])
async def http_session_status(request: Request) -> JSONResponse:
    denied = _check_http_auth(request)
    if denied is not None:
        return denied
    return JSONResponse(get_engine().session_status())


# ======================================================================
# MCP Resources (Deep Aspen Understanding on Demand)
# ======================================================================
@mcp.resource("aspen://knowledge/mental-model")
def resource_mental_model() -> str:
    """Aspen Plus V14 5-layer architecture, 4-layer thermo model, 4-layer errors, and Tri-Transfer+Reaction principles."""
    return _read_kit_file("mental_model.md")


@mcp.resource("aspen://knowledge/iron-rules")
def resource_iron_rules() -> str:
    """The 10 non-negotiable COM/staging iron rules and 12 confirmed Aspen V14 dead ends."""
    return _read_kit_file("iron_rules_and_dead_ends.md")


@mcp.resource("aspen://knowledge/routing-guide")
def resource_routing_guide() -> str:
    """Multi-core routing guide: when to use MCP Tools, Resources, Python SDK, Rich CLI, or HTTP Gateway."""
    return _read_kit_file("routing_guide.md")


@mcp.resource("aspen://knowledge/health")
def resource_health() -> str:
    """Live environment readiness JSON (KB, recon JSONs, Help FTS5 DB, LocalDB/APED, pure-ASCII stage root)."""
    return json.dumps(get_engine().health(), indent=2, ensure_ascii=False)


@mcp.resource("aspen://knowledge/inp-cookbook")
def resource_inp_cookbook() -> str:
    """Clean-room .inp sentence cookbook: file skeleton, stream substreams, unit blocks, inline units, and COM-only fields."""
    return _read_kit_file("inp_sentence_cookbook.md")


@mcp.resource("aspen://knowledge/distillation-guide")
def resource_distillation_guide() -> str:
    """RadFrac DOF, complex pressure-swing/double-effect distillation, 3-phase VLLE, Bennett-83/Fair-61 hydraulics, and RateSep guide."""
    return _read_kit_file("distillation_engineering_guide.md")


@mcp.resource("aspen://knowledge/property-electrolyte-guide")
def resource_property_electrolyte_guide() -> str:
    """First-principles gamma-phi vs phi-phi selection, BIP discipline, ELECNRTL vs ENRTL-RK, K-STOIC basis, and Pitzer guide."""
    return _read_kit_file("property_and_electrolyte_guide.md")


@mcp.resource("aspen://knowledge/reactors-solids-guide")
def resource_reactors_solids_guide() -> str:
    """Reactor family selection, Ea unit underflow guard, LHHW rules, and solids/PSD/NC/Dryer/Cfuge/FluidBed guidelines."""
    return _read_kit_file("reactors_and_solids_guide.md")


@mcp.resource("aspen://knowledge/analysis-eo-guide")
def resource_analysis_eo_guide() -> str:
    """SENSITIVITY grids, DESIGN-SPEC inline specs, CALCULATOR col-7 Fortran, CONVERGENCE/TEAR, and SM-to-EO workflow."""
    return _read_kit_file("analysis_and_eo_guide.md")


@mcp.resource("aspen://knowledge/agent-playbook")
def resource_agent_playbook() -> str:
    """9-step unattended simulation playbook, 10 COM/staging iron rules, capability matrix, and 3-step unfamiliar-block method."""
    return _read_kit_file("agent_playbook.md")


@mcp.resource("aspen://knowledge/com-tree-addressing")
def resource_com_tree_addressing() -> str:
    """24 \\Data domains, hidden Input nodes (HAP_ISHIDDEN=47), AttributeValue(6), 4 table addressing patterns, and RSTOIC COEF/COEF1 rules."""
    return _read_kit_file("com_tree_and_addressing.md")


@mcp.resource("aspen://knowledge/distillation-vlle-hydraulics-ratesep")
def resource_distillation_vlle_hydraulics_ratesep() -> str:
    """Deep 3-phase VLLE + DECANTERS, Bennett-83/Fair-61 tray hydraulics, and RateSep non-equilibrium MERQ/Onda-68/DISCRXN guide."""
    return _read_kit_file("distillation_vlle_hydraulics_ratesep.md")


# ======================================================================
# MCP Prompts (Guided Chemical Engineering Workflows)
# ======================================================================
@mcp.prompt()
def design_new_flowsheet(process_goal: str) -> str:
    """Structured 9-step chemical engineering workflow for designing a new Aspen Plus simulation."""
    return (
        f"Design an Aspen Plus simulation for: {process_goal}\n\n"
        "Follow the verified 9-step chemical engineering simulation workflow strictly:\n"
        "1. Read `aspen://knowledge/mental-model`, `aspen://knowledge/agent-playbook`, and `aspen://knowledge/iron-rules`.\n"
        "2. Resolve all species with `aspen_component_lookup` (verify <=8-char CIDs, ions, missing TC/PC/DHFORM).\n"
        "3. Run `aspen_property_select` and present top candidates + BIP coverage + silent-failure risks for user sign-off.\n"
        "4. Look up unit block syntax with `aspen_block_recipe` / `aspen_schema_lookup` and screen with `aspen_dead_ends_check`.\n"
        "5. Run `aspen_preflight_audit` (Step 5.5) until all CRITICAL issues are resolved.\n"
        "6. Open via `aspen_session_open`, execute `aspen_session_run`, verify via `aspen_balance_verify` (mass + atom + energy), "
        "and run column/rep diagnostics before delivery."
    )


@mcp.prompt()
def audit_existing_model(model_path: str) -> str:
    """Comprehensive pre-run Layer 1-4 audit workflow for an existing .inp or .bkp model."""
    return (
        f"Perform a rigorous pre-run audit on Aspen Plus model: {model_path}\n\n"
        "1. Run `aspen_preflight_audit` with `modules='all'` and `emit_patch=True`.\n"
        "2. Explain the physical consequence of every CRITICAL/WARN finding and show any recommended SI BIP patch.\n"
        "3. Screen with `aspen_dead_ends_check`."
    )


@mcp.prompt()
def troubleshoot_aspen_issue(symptom: str) -> str:
    """4-layer fault-isolation workflow for Aspen Plus parse, write, runtime, or silent-physics issues."""
    return (
        f"Troubleshoot Aspen Plus V14 issue: {symptom}\n\n"
        "1. Classify the symptom into the 4-layer error model (Parse / Write / Runtime / Silent Physics).\n"
        "2. For COM 2041 parse rejections, use `aspen_inp_bisect` to pinpoint the exact failing sentence.\n"
        "3. For runtime errors, run `aspen_rep_diagnose` and query `aspen_help_search` / `aspen_schema_lookup`.\n"
        "4. Isolate fixes on a minimal 2-block flowsheet before patching full plants."
    )


# ======================================================================
# Domain 1: Knowledge, Catalog, Help FTS5 & Dead-End Guard (9 Tools)
# ======================================================================
@mcp.tool()
def aspen_health_check() -> dict[str, Any]:
    """Check readiness of the Aspen Plus V14 knowledge base, Help FTS5 DB, LocalDB/APED, and pure-ASCII stage dir."""
    return get_engine().health()


@mcp.tool()
def aspen_component_lookup(names: list[str]) -> dict[str, Any]:
    """Resolve species names, formulas, or CAS numbers (181 built-in public species; expandable via optional local KB) and validate <=8-char CIDs."""
    return get_engine().lookup_components(names)


@mcp.tool()
def aspen_schema_lookup(
    block: str | None = None,
    query: str | None = None,
    limit: int = 30,
) -> dict[str, Any]:
    """Search Aspen Plus Input/Output variable definitions (31 built-in core variables across 4 blocks; run `aspen-cli init-index` on a licensed install to index all local Engine\\Dat\\*.xml blocks)."""
    return get_engine().lookup_schema(block=block, query=query, limit=limit)


@mcp.tool()
def aspen_block_recipe(
    block_type: str | None = None,
    status: str | None = None,
    query: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """Look up verified .inp sentence recipes and coverage metadata (76 built-in entries covering all 74 standard Aspen unit blocks; expandable via optional local KB)."""
    return get_engine().get_block_recipe(block_type=block_type, status=status, query=query, limit=limit)


@mcp.tool()
def aspen_kop_lookup(
    model: str | None = None,
    query: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """Look up KOP option-code semantics (22 built-in core thermodynamic models; run `aspen-cli init-help` on a licensed install to locally decode ~97+ models from Aspen Help)."""
    return get_engine().lookup_kop(model=model, query=query, limit=limit)


@mcp.tool()
def aspen_help_search(
    query: str,
    subsystem: str | None = None,
    limit: int = 10,
    examples_only: bool = False,
) -> dict[str, Any]:
    """Search the local Aspen Plus Help FTS5 index (generate locally via `aspen-cli init-help` on a licensed install, or set ASPEN_HELP_DB)."""
    return get_engine().search_help(query=query, subsystem=subsystem, limit=limit, examples_only=examples_only)


@mcp.tool()
def aspen_help_read_topic(topic_path: str, max_chars: int = 6000) -> dict[str, Any]:
    """Read the markdown content of an official V14 Help topic returned by aspen_help_search."""
    return get_engine().read_help_topic(topic_path=topic_path, max_chars=max_chars)


@mcp.tool()
def aspen_templates_list() -> dict[str, Any]:
    """List verified .inp/.bkp/.rep skeleton templates and harvested block sentence files."""
    return get_engine().list_templates()


@mcp.tool()
def aspen_dead_ends_check(text_or_plan: str) -> dict[str, Any]:
    """Screen a flowsheet plan, .inp draft, or script against all 12 confirmed Aspen Plus V14 dead ends & traps."""
    return get_engine().check_dead_ends(text_or_plan).model_dump(mode="json")


# ======================================================================
# Domain 2: Thermodynamics & Property Selection (3 Tools)
# ======================================================================
@mcp.tool()
def aspen_property_select(
    components: list[str],
    temp_c: float = 80.0,
    temp_max_c: float | None = None,
    pres_bar: float = 1.013,
    process: str = "general",
    phases: str = "AUTO",
    nonideal: bool = False,
    top_n: int = 5,
) -> dict[str, Any]:
    """Recommend ranked Aspen Plus property methods (80 built-in OptionSets; optional local KB adds SQL BIP coverage) with warnings and starter .inp snippet."""
    return get_engine().select_property_method(
        components,
        temp_c=temp_c,
        temp_max_c=temp_max_c,
        pres_bar=pres_bar,
        process=process,
        phases=phases,
        nonideal=nonideal,
        top_n=top_n,
    )


@mcp.tool()
def aspen_property_explain(opset: str) -> dict[str, Any]:
    """Inspect the 4-layer anatomy (routes, models, KOPs, compatible databanks, silent risks) of built-in OptionSets (80 built-in; expandable via optional local KB)."""
    return get_engine().explain_property_method(opset)


@mcp.tool()
def aspen_bip_decrypt(
    components: list[str],
    opset: str,
    phases: str = "AUTO",
    noaspenpcd: bool = True,
) -> dict[str, Any]:
    """Audit pairwise BIP requirements and emit clean-room UNIFAC estimation guidance (or optional external KB patch)."""
    return get_engine().decrypt_bips(components, opset, phases=phases, noaspenpcd=noaspenpcd)


# ======================================================================
# Domain 4: Unified Step 5.5 Preflight Gate (1 Tool)
# ======================================================================
@mcp.tool()
def aspen_preflight_audit(
    file_path: str | None = None,
    inp_text: str | None = None,
    modules: str = "auto",
    phases: str = "AUTO",
    emit_patch: bool = True,
    apply_patch_to: str | None = None,
) -> dict[str, Any]:
    """Run unified Step 5.5 preflight (syntax + prop + elec + reactor + solids) on a model file or raw .inp text."""
    if not file_path and not inp_text:
        raise ValueError("Provide either file_path (.inp/.bkp) or inp_text.")
    if file_path:
        res = get_engine().preflight_file(
            Path(file_path),
            modules=modules,
            phases=phases,
            emit_patch=emit_patch,
            apply_patch_to=apply_patch_to,
        )
        return res.model_dump(mode="json")
    assert inp_text is not None
    return get_engine().preflight_inp_text(
        inp_text,
        modules=modules,
        phases=phases,
        emit_patch=emit_patch,
    )


# ======================================================================
# Domain 5: Managed Stateful STA COM Session Runtime (8 Tools)
# ======================================================================
@mcp.tool()
def aspen_session_open(
    source_file: str,
    visible: bool = True,
    auto_preflight_patch: bool = True,
    enforce_preflight: bool = True,
    strip_prop_tables: bool = True,
    com_patches: list[dict[str, Any]] | None = None,
    pre_kill_wait: float = 8.0,
) -> dict[str, Any]:
    """Open an .inp/.bkp in a stateful warm STA COM session with pure-ASCII staging and Step 5.5 preflight gate."""
    return get_engine().open_session(
        source_file,
        visible=visible,
        auto_preflight_patch=auto_preflight_patch,
        enforce_preflight=enforce_preflight,
        strip_prop_tables=strip_prop_tables,
        com_patches=com_patches,
        pre_kill_wait=pre_kill_wait,
    )


@mcp.tool()
def aspen_session_status() -> dict[str, Any]:
    """Inspect active warm COM session status, staged path, run count, last health, and cross-process lock state."""
    return get_engine().session_status()


@mcp.tool()
def aspen_session_close(post_kill_wait: float = 2.0) -> dict[str, Any]:
    """Close the active Aspen Plus session, clean up staging directory and zombie processes, and release COM lock."""
    return get_engine().close_session(post_kill_wait=post_kill_wait)


@mcp.tool()
def aspen_tree_get(
    paths: list[str],
    include_children: bool = False,
    max_children: int = 50,
) -> dict[str, Any]:
    """Batch read \\Data\\... COM tree nodes (values, UnitString, and optional child element listing)."""
    return get_engine().tree_get(paths, include_children=include_children, max_children=max_children)


@mcp.tool()
def aspen_tree_set(updates: list[dict[str, Any]]) -> dict[str, Any]:
    """Batch write \\Data\\... input nodes (each item: {'path': str, 'value': Any, 'unit': optional str}) with readback."""
    return get_engine().tree_set(updates)


@mcp.tool()
def aspen_session_run(reinit: bool = False, timeout_sec: float = 180.0) -> dict[str, Any]:
    """Run the open warm Aspen Plus simulation with timeout watchdog and structured PER_ERROR/UOSSTAT2/BLKSTAT health."""
    return get_engine().run_session(reinit=reinit, timeout_sec=timeout_sec)


@mcp.tool()
def aspen_session_export(
    dest_path: str,
    kind: str = "rep",
    strip_pure_prop_table: bool = True,
) -> dict[str, Any]:
    """Export active simulation to 'rep' (Export 2), 'inp' (Export 4), or 'bkp' (SaveAs); supports Chinese/spaced dest paths."""
    return get_engine().export_session(dest_path, kind=kind, strip_pure_prop_table=strip_pure_prop_table)


@mcp.tool()
def aspen_inp_bisect(
    file_path: str | None = None,
    inp_text: str | None = None,
    max_trials: int = 16,
    pre_kill_wait: float = 5.0,
) -> dict[str, Any]:
    """Binary-search an .inp file that fails InitFromFile2 (COM 2041) to isolate the exact offending section & sentence."""
    if not file_path and not inp_text:
        raise ValueError("Provide either file_path or inp_text.")
    if file_path:
        return get_engine().bisect_inp(file_path, is_text=False, max_trials=max_trials, pre_kill_wait=pre_kill_wait)
    assert inp_text is not None
    return get_engine().bisect_inp(inp_text, is_text=True, max_trials=max_trials, pre_kill_wait=pre_kill_wait)


# ======================================================================
# Domain 6: Results Extraction, Conservation & Column Diagnostics (8 Tools)
# ======================================================================
@mcp.tool()
def aspen_results_streams(
    stream_names: list[str] | None = None,
    include_components: bool = True,
) -> dict[str, Any]:
    """Extract verified stream properties (RES_TEMP, RES_PRES, TOT_FLOW, MASSFLMX, MOLEFRAC/FLOW, MASSFRAC/FLOW + units)."""
    return get_engine().extract_streams(stream_names=stream_names, include_components=include_components)


@mcp.tool()
def aspen_results_blocks(
    block_names: list[str] | None = None,
    include_stage_profiles: bool = True,
) -> dict[str, Any]:
    """Extract block health, duties, temperatures, pressures, and stage-by-stage RadFrac column profiles."""
    return get_engine().extract_blocks(block_names=block_names, include_stage_profiles=include_stage_profiles)


@mcp.tool()
def aspen_results_sensitivity(sens_id: str) -> dict[str, Any]:
    """Extract native SENSITIVITY table rows (SENSVAR) for the given sensitivity ID from the active session."""
    return get_engine().extract_sensitivity(sens_id)


@mcp.tool()
def aspen_balance_verify(
    feed_streams: list[str] | None = None,
    product_streams: list[str] | None = None,
    formula_map: dict[str, str] | None = None,
    mass_tol_pct: float = 0.1,
    atom_tol_pct: float = 0.5,
    energy_tol_pct: float = 2.0,
) -> dict[str, Any]:
    """Independently verify Mass, Element/Atom (reactive-safe!), and Energy conservation on the active simulation."""
    return get_engine().verify_session_balances(
        feed_streams=feed_streams,
        product_streams=product_streams,
        formula_map=formula_map,
        mass_tol_pct=mass_tol_pct,
        atom_tol_pct=atom_tol_pct,
        energy_tol_pct=energy_tol_pct,
    )


@mcp.tool()
def aspen_rep_diagnose(rep_path: str | None = None, rep_text: str | None = None) -> dict[str, Any]:
    """Parse an Aspen .rep file (or auto-export from active session) into structured errors, warnings, and repair actions."""
    return get_engine().diagnose_rep(rep_path=rep_path, rep_text=rep_text)


@mcp.tool()
def aspen_diag_radfrac(
    rep_path: str | None = None,
    block: str | None = None,
    include_telemetry: bool = True,
) -> dict[str, Any]:
    """Run RadFrac health check and stage profile diagnostics on a .rep file or the active session."""
    return get_engine().diagnose_radfrac(rep_path=rep_path, block=block, include_telemetry=include_telemetry)


@mcp.tool()
def aspen_diag_vlle(rep_path: str | None = None, block: str | None = None) -> dict[str, Any]:
    """Run 3-phase VLLE & internal decanter diagnostics on a .rep file or the active session."""
    return get_engine().diagnose_vlle(rep_path=rep_path, block=block)


@mcp.tool()
def aspen_diag_hydraulics(
    rep_path: str | None = None,
    block: str | None = None,
    diameter_m: float | None = None,
    tray_spacing_m: float | None = None,
    op_qv_m3_s: float | None = None,
    op_ql_m3_s: float | None = None,
) -> dict[str, Any]:
    """Run Bennett-83 / Fair-61 tray hydraulics & operating envelope diagnostics; returns INSUFFICIENT_DATA with explicit assumptions if geometry/flows are absent from .rep."""
    return get_engine().diagnose_hydraulics(
        rep_path=rep_path,
        block=block,
        diameter_m=diameter_m,
        tray_spacing_m=tray_spacing_m,
        op_qv_m3_s=op_qv_m3_s,
        op_ql_m3_s=op_ql_m3_s,
    )


@mcp.tool()
def aspen_diag_ratesep(rep_path: str | None = None, block: str | None = None) -> dict[str, Any]:
    """Run RateSep non-equilibrium mass-transfer diagnostics (Onda-68 / Chilton-Colburn) on a .rep or active session."""
    return get_engine().diagnose_ratesep(rep_path=rep_path, block=block)


# ======================================================================
# Domain 3 Tools: Declarative Flowsheet IR Compiler & Template Surgeon (4 Tools)
# ======================================================================
@mcp.tool()
def aspen_flowsheet_compile(
    flowsheet_ir: dict[str, Any],
    run_preflight: bool = True,
    write_inp_to: str | None = None,
) -> dict[str, Any]:
    """Compile a declarative Flowsheet IR JSON (25 core blocks + 6 analysis types) into verified .inp + COM patch plan + Step 5.5 auto-BIP patches."""
    return get_engine().compile_flowsheet(
        flowsheet_ir,
        run_preflight=run_preflight,
        write_inp_to=write_inp_to,
    )


@mcp.tool()
def aspen_template_prune(
    file_path: str,
    rxn_set_id: str,
    keep_rxn_nos: list[int],
    write_to: str | None = None,
) -> dict[str, Any]:
    """Verbatim-preserving reaction pruner (for complex LHHW/official .inp templates): keeps exact sentences for selected reactions without corrupting syntax."""
    return get_engine().prune_reactions(
        Path(file_path),
        rxn_set_id=rxn_set_id,
        keep_rxn_nos=keep_rxn_nos,
        write_to=write_to,
    )


@mcp.tool()
def aspen_analysis_append(
    analysis_spec: dict[str, Any],
    file_path: str | None = None,
    inp_text: str | None = None,
    write_to: str | None = None,
) -> dict[str, Any]:
    """Safely append a verified SENSITIVITY (single or multi-VARY grid), DESIGN-SPEC, OPTIMIZATION, CALCULATOR (auto col-7 Fortran), or CONVERGENCE section."""
    if not file_path and not inp_text:
        raise ValueError("Provide either file_path or inp_text.")
    src: str | Path = Path(file_path) if file_path else (inp_text or "")
    return get_engine().append_analysis(src, analysis_spec, write_to=write_to)


@mcp.tool()
def aspen_flowsheet_ir_schema(compact: bool = False) -> dict[str, Any]:
    """Return the JSON Schema of FlowsheetIR (pass compact=True for a concise field overview instead of full JSON Schema)."""
    from .builder import FlowsheetIR

    full = FlowsheetIR.model_json_schema()
    if not compact:
        return full
    return {
        "title": full.get("title"),
        "required": full.get("required", []),
        "top_level_fields": list((full.get("properties") or {}).keys()),
        "definitions": sorted((full.get("$defs") or {}).keys()),
        "hint": "Call with compact=False to retrieve the complete JSON Schema.",
    }


# ======================================================================
# Domain 7 Tools: Autonomous Closed-Loop Workflows & Step 9 Delivery (4 Tools)
# ======================================================================
@mcp.tool()
def aspen_workflow_build_and_run(
    flowsheet_ir: dict[str, Any],
    max_repair_rounds: int = 3,
    deliver_dir: str | None = None,
    model_name: str = "aspen_model",
    visible: bool = True,
    close_after: bool = True,
    enforce_preflight: bool = True,
    assumptions: list[str] | None = None,
) -> dict[str, Any]:
    """End-to-end closed loop: compile FlowsheetIR -> Step 5.5 preflight/BIP patch -> STA COM open -> Run2 -> <=3 repair rounds -> balances -> optional Step 9 delivery bundle."""
    return get_engine().build_and_run(
        flowsheet_ir,
        max_repair_rounds=max_repair_rounds,
        deliver_dir=deliver_dir,
        model_name=model_name,
        visible=visible,
        close_after=close_after,
        enforce_preflight=enforce_preflight,
        assumptions=assumptions,
    )


@mcp.tool()
def aspen_workflow_calibrate_kinetics(
    block_id: str,
    rxn_set_id: str,
    inlet_stream: str,
    outlet_stream: str,
    limiting_comp: str,
    rxn_no: int = 1,
    target_conversion: float | None = None,
    residence_time_hr: float | None = None,
    max_iter: int = 4,
) -> dict[str, Any]:
    """Warm-session empirical RCSTR residence-time volume sizing (VOL = Q*tau) and/or PRE-EXP rate-constant calibration."""
    return get_engine().calibrate_kinetics(
        block_id=block_id,
        rxn_set_id=rxn_set_id,
        rxn_no=rxn_no,
        inlet_stream=inlet_stream,
        outlet_stream=outlet_stream,
        limiting_comp=limiting_comp,
        target_conversion=target_conversion,
        residence_time_hr=residence_time_hr,
        max_iter=max_iter,
    )


@mcp.tool()
def aspen_workflow_sweep_optimize(
    mode: str,
    param_paths: list[str],
    read_paths: dict[str, str],
    grid_points: list[list[float]] | None = None,
    bounds: list[list[float]] | None = None,
    objective_expr: str | None = None,
    direction: str = "minimize",
    maxiter: int = 8,
    popsize: int = 4,
    checkpoint_jsonl: str | None = None,
    csv_out: str | None = None,
) -> dict[str, Any]:
    """Warm-session parametric sweep (`mode='sweep'` with `grid_points`) or SciPy Differential Evolution (`mode='de'` with `bounds` + `objective_expr`) with JSONL checkpoint/resume."""
    m = mode.strip().lower()
    if m == "sweep":
        if not grid_points:
            raise ValueError("grid_points is required for mode='sweep'.")
        return get_engine().sweep_parameters(
            param_paths=param_paths,
            grid_points=grid_points,
            read_paths=read_paths,
            checkpoint_jsonl=checkpoint_jsonl,
            csv_out=csv_out,
        )
    if m == "de":
        if not bounds or not objective_expr:
            raise ValueError("bounds and objective_expr are required for mode='de'.")
        return get_engine().optimize_de(
            param_paths=param_paths,
            bounds=[(float(b[0]), float(b[1])) for b in bounds],
            read_paths=read_paths,
            objective_expr=objective_expr,
            direction=direction,
            maxiter=maxiter,
            popsize=popsize,
            checkpoint_jsonl=checkpoint_jsonl,
        )
    raise ValueError("mode must be 'sweep' or 'de'.")


@mcp.tool()
def aspen_deliver_bundle(
    output_dir: str,
    model_name: str = "aspen_model",
    assumptions: list[str] | None = None,
) -> dict[str, Any]:
    """Package active Aspen Plus simulation into Step 9 deliverables (.bkp, clean .inp, .rep, CSVs, Excel workbook, and Audit/Assumptions Dossier)."""
    return get_engine().deliver_bundle(
        output_dir,
        model_name=model_name,
        assumptions=assumptions,
    )


# ======================================================================
# Model Introspection & Safe Experimentation Tools (5 Tools -> 43 Total)
# ======================================================================
@mcp.tool()
def aspen_model_dossier() -> dict[str, Any]:
    """One-call panoramic dossier of an open .bkp/.inp: components, property method, topology & recycle loops, blocks, reactions, analysis tools, and run health."""
    return get_engine().model_dossier()


@mcp.tool()
def aspen_session_snapshot(name: str, note: str = "") -> dict[str, Any]:
    """Capture a named lightweight .inp snapshot inside the pure-ASCII sandbox for safe parameter experimentation."""
    return get_engine().snapshot_session(name, note=note)


@mcp.tool()
def aspen_session_diff(snapshot_a: str, snapshot_b: str | None = None, max_lines: int = 120) -> dict[str, Any]:
    """Compute a unified diff between two snapshots (or between snapshot_a and the current open model)."""
    return get_engine().diff_snapshots(snapshot_a, snapshot_b, max_lines=max_lines)


@mcp.tool()
def aspen_session_rollback(name: str, visible: bool = True) -> dict[str, Any]:
    """Rollback the active Aspen Plus session to a previously captured named snapshot."""
    return get_engine().rollback_snapshot(name, visible=visible)


@mcp.tool()
def aspen_component_verify_live() -> dict[str, Any]:
    """Verify all components in the open Aspen Plus session resolved cleanly against the user's own licensed databanks (DBNAME/ANAME)."""
    return get_engine().verify_components_live()


def main() -> None:
    ap = argparse.ArgumentParser(description="Aspen Plus V14 Multi-Transport MCP Server")
    ap.add_argument(
        "--transport",
        choices=["stdio", "streamable-http", "sse"],
        default="stdio",
        help="MCP transport mode (default: stdio)",
    )
    ap.add_argument("--host", default="127.0.0.1", help="Bind host for HTTP/SSE transport")
    ap.add_argument("--port", type=int, default=8765, help="Bind port for HTTP/SSE transport")
    args = ap.parse_args()

    if args.transport in ("streamable-http", "sse"):
        if args.host not in ("127.0.0.1", "localhost", "::1") and not get_engine().config.mcp_api_key:
            raise SystemExit(
                "Refusing to bind non-loopback HTTP/SSE host without ASPEN_MCP_API_KEY set. "
                "Bind 127.0.0.1 or set ASPEN_MCP_API_KEY for remote access."
            )
        mcp.run(transport=args.transport, host=args.host, port=args.port)
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
