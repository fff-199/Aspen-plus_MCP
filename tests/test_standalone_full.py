"""Comprehensive cross-platform standalone + Fake COM + Security + 43-tool MCP test suite (0 Aspen required)."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import openpyxl
import pytest
from typer.testing import CliRunner

from aspen_auto import AspenAuto, AspenAutoConfig, is_ascii_safe_path
from aspen_auto.cli import app as cli_app
from aspen_auto.mcp_server import mcp
from aspen_auto.workflows.safe_expr import safe_eval_math_expr

from fakes import FakeApwnDocument


def _make_standalone_engine(tmp_path: Path, *, with_fake_com: bool = False) -> AspenAuto:
    cfg = AspenAutoConfig(
        kb_root=None,
        aspen_plus_root=None,
        aspen_version="14.0",
        local_cache_dir=tmp_path / "cache",
        stage_root=tmp_path / "stage_ascii",
        allow_global_kill=False,
    )
    return AspenAuto(config=cfg, com_factory=FakeApwnDocument if with_fake_com else None)


def test_standalone_health_catalog_thermo_and_preflight(tmp_path: Path) -> None:
    eng = _make_standalone_engine(tmp_path)
    h = eng.health()
    assert h["ready_offline"] is True
    assert h["checks"]["mode"] == "standalone"
    assert h["checks"]["default_databank"] == "APV140 PURE40"
    assert is_ascii_safe_path(h["checks"]["stage_root"]) is True

    # Built-in components, schema, blocks, KOP, dead-ends
    comps = eng.lookup_components(["THF", "WATER", "FE+3"])
    assert comps["found_count"] == 3
    assert comps["components"][2]["is_ion"] is True

    sch = eng.lookup_schema(block="RADFRAC", query="TEMP")
    assert sch["returned_variables"] >= 1

    blk = eng.get_block_recipe(block_type="RADFRAC")
    assert blk["blocks"][0]["blockType"] == "RADFRAC"
    assert "COL-CONFIG" in blk["blocks"][0]["verified_snippet"]

    kop = eng.lookup_kop(model="PITZER")
    assert "PITZER" in kop["models"]

    de = eng.check_dead_ends("CASE-STUDY S1\nPROPERTIES WILSON ; DECANTER\nREBOILER=KETTLE")
    assert de.clean is False
    assert {hit.id for hit in de.hits} >= {7, 10, 11}

    # Standalone thermodynamic selector across 4 regimes
    assert eng.select_property_method(["THF", "H2O"], process="azeotrope")["recommended_methods"][0]["option_set"] in ("NRTL", "NRTL-RK")
    assert eng.select_property_method(["ACETIC-ACID", "WATER"])["recommended_methods"][0]["option_set"] == "NRTL-HOC"
    assert eng.select_property_method(["NA+", "CL-", "H2O"])["recommended_methods"][0]["option_set"] == "ELECNRTL"
    assert eng.select_property_method(["CH4", "C2H6", "C3H8"], pres_bar=30.0)["recommended_methods"][0]["option_set"] == "PENG-ROB"

    # Standalone Step 5.5 preflight catches silent NOASPENPCD NRTL collapse + unbalanced STOIC
    bad_inp = (
        "IN-UNITS ENG\n"
        "DATABANKS 'APV140 PURE40' / NOASPENPCD\n"
        "COMPONENTS\n    THF TETRAHYDROFURAN\n    H2O WATER\n"
        "PROPERTIES NRTL\n"
        "BLOCK MY_C1 RADFRAC\n"
        "REACTIONS R-1 POWERLAW\n"
        "    STOIC 1 MIXED CH4 -1. / H2O -1. / CO 1. / H2 2.\n"
    )
    pf = eng.preflight_inp_text(bad_inp, modules="all")
    codes = {f["code"] for f in pf["findings"]}
    assert pf["overall_status"] == "CRITICAL"
    assert "NOASPENPCD_MISSING_GAMMA_BIPS" in codes
    assert "INP_ID_CONTAINS_UNDERSCORE" in codes
    assert "REACTOR_STOIC_ATOM_IMBALANCE" in codes
    assert "INP_ENG_UNITS_TRAP" in codes


def test_local_xml_schema_indexer(tmp_path: Path) -> None:
    fake_dat = tmp_path / "Engine" / "Dat"
    fake_dat.mkdir(parents=True)
    (fake_dat / "BlockRadFrac.xml").write_text(
        '<Block><Param name="NSTAGE" type="Integer"/><Param name="COND_DUTY" type="DoubleWithUnit"/></Block>',
        encoding="utf-8",
    )
    (fake_dat / "StreamMixed.xml").write_text(
        '<Stream><Param name="RES_TEMP" type="DoubleWithUnit"/></Stream>',
        encoding="utf-8",
    )
    eng = _make_standalone_engine(tmp_path)
    idx_res = eng.init_local_index(engine_dat_dir=fake_dat)
    assert idx_res["indexed"] is True
    assert idx_res["block_files"] == 1
    assert idx_res["other_files"] == 1
    assert idx_res["total_variables"] == 3
    sch = eng.lookup_schema(block="RADFRAC", query="COND_DUTY")
    assert sch["source"] == "local_xml_index"
    assert sch["returned_variables"] == 1


def test_local_help_fts5_indexer_and_search(tmp_path: Path) -> None:
    # Mimic real MadCap Flare Subsystems/<subsys>/Content/... layout + Option Codes HTML table
    radfrac_dir = tmp_path / "help_html" / "Subsystems" / "radfrac" / "Content" / "html"
    radfrac_dir.mkdir(parents=True)
    (radfrac_dir / "conv_tuning.htm").write_text(
        "<html><head><title>RadFrac Convergence Tuning</title></head>"
        "<body><h1>RadFrac</h1><p>Increase MAXOL or switch Inside-Out to Newton for azeotropic columns.</p></body></html>",
        encoding="utf-8",
    )
    ref2_dir = tmp_path / "help_html" / "Subsystems" / "ref2" / "Content" / "html"
    ref2_dir.mkdir(parents=True)
    (ref2_dir / "optioncodesforactivitycoefficientmodels.htm").write_text(
        "<html><head><title>Option Codes for Activity Coefficient Models</title></head>"
        "<body><table>"
        "<tr><th>Model</th><th>Option Code</th><th>Value</th><th>Description</th></tr>"
        "<tr><td>GMNRTLX</td><td>1</td><td>0</td><td>Default binary mixing rule</td></tr>"
        "<tr><td></td><td>1</td><td>1</td><td>Extended temperature polynomial</td></tr>"
        "</table></body></html>",
        encoding="utf-8",
    )
    # UI skin chrome should be ignored by _infer_help_subsystem
    skin_dir = tmp_path / "help_html" / "Skins" / "Default"
    skin_dir.mkdir(parents=True)
    (skin_dir / "toolbar.htm").write_text("<html><body>Toolbar chrome</body></html>", encoding="utf-8")

    cli_help = tmp_path / "aspen.help"
    cli_help.write_text("ASPEN CLI usage: specify input deck and report destination.\n", encoding="utf-8")

    eng = _make_standalone_engine(tmp_path)
    assert eng.health()["ready_help_fts5"] is False

    res = eng.init_local_help_index(
        html_dirs=[tmp_path / "help_html"],
        help_files=[cli_help],
        include_examples_pdf=False,
    )
    assert res["indexed"] is True
    assert res["topics_indexed"] == 3
    assert res["subsystems_count"] == 3  # radfrac, ref2, cli_help (Skins ignored)
    assert res["kop_models_indexed"] >= 1
    assert eng.health()["ready_help_fts5"] is True

    hits = eng.search_help("azeotropic MAXOL", subsystem="radfrac")
    assert hits["available"] is True
    assert hits["count"] == 1
    topic_path = hits["results"][0]["md_path"]
    doc = eng.read_help_topic(topic_path)
    assert doc["found"] is True
    assert "Inside-Out" in doc["content"]

    # Local KOP dictionary extracted from user's Help HTML is automatically merged into lookup_kop()
    kop_res = eng.lookup_kop(model="GMNRTLX")
    assert kop_res["source"] == "local_help_kop_index"
    assert "GMNRTLX" in kop_res["models"]
    assert "KOP(1)" in kop_res["models"]["GMNRTLX"]


def test_security_ast_evaluator_blocks_code_injection_and_workdir_guard(tmp_path: Path) -> None:
    # Valid math expressions work
    assert safe_eval_math_expr("reb_duty + 100.0 * abs(x[0] - 2.5)", {"reb_duty": 50.0, "x": [3.0]}) == 100.0

    # Sandbox escape / code injection MUST be rejected!
    for evil in (
        "().__class__.__bases__[0].__subclasses__()",
        "__import__('os').system('echo pwned')",
        "open('secret.txt').read()",
        "lambda x: x",
    ):
        with pytest.raises((ValueError, SyntaxError)):
            safe_eval_math_expr(evil, {"x": [1.0]})

    # Write-path restriction guardrail
    safe_dir = tmp_path / "allowed"
    safe_dir.mkdir()
    cfg = AspenAutoConfig(kb_root=None, allowed_workdirs=[safe_dir], stage_root=tmp_path / "stg")
    assert cfg.validate_write_path(safe_dir / "ok.inp") == (safe_dir / "ok.inp").resolve()
    with pytest.raises(PermissionError):
        cfg.validate_write_path(tmp_path / "outside.inp")


def test_fake_com_full_lifecycle_dossier_snapshot_rollback_sweep_and_delivery(tmp_path: Path) -> None:
    eng = _make_standalone_engine(tmp_path, with_fake_com=True)
    ir = json.loads((Path(__file__).resolve().parent.parent / "examples" / "01_flowsheet_ir_radfrac.json").read_text(encoding="utf-8"))

    # 1. Closed-loop build_and_run + Step 9 delivery into a Chinese + space folder!
    deliver_dir = tmp_path / "中文 交付目录+v1"
    res = eng.build_and_run(ir, deliver_dir=deliver_dir, model_name="bt_mock", close_after=False)
    try:
        assert res["converged"] is True
        assert res["balances"]["status"] == "PASS"
        assert res["balances"]["mass_balance"]["rel_err_pct"] == 0.0
        assert res["balances"]["atom_balance"]["passed"] is True
        assert res["balances"]["energy_balance"]["passed"] is True

        arts = res["delivery"]["artifacts"]
        for k in ("bkp", "inp", "rep", "streams_csv", "blocks_csv", "excel", "dossier_md"):
            assert Path(arts[k]).exists()
        wb = openpyxl.load_workbook(arts["excel"])
        assert set(wb.sheetnames) == {"Streams", "Blocks", "Balances"}

        # 2. One-call panoramic Model Dossier (verifies AttributeValue(6) block type resolution)
        dossier = eng.model_dossier()
        assert dossier["property_method"] == "NRTL"
        assert dossier["component_count"] == 2
        assert dossier["blocks"][0]["type"] == "RadFrac"
        assert "TOTSTAT" not in dossier["run_health"]
        assert dossier["boundary_feeds"] == ["FEED"]
        assert sorted(dossier["boundary_products"]) == ["BOT", "TOP"]
        assert "S-RR" in dossier["analysis_tools"]["sensitivity"]

        # 3. Snapshot -> Mutate -> Diff -> Rollback
        s1 = eng.snapshot_session("baseline", note="RR=2.0")
        assert s1["snapshotted"] is True

        eng.tree_set([{"path": r"\Data\Blocks\C1\Input\BASIS_RR", "value": 4.0}])
        diff = eng.diff_snapshots("baseline")
        assert diff["identical"] is False
        assert "MOLE-RR=4.0" in diff["diff"]

        rb = eng.rollback_snapshot("baseline")
        assert rb["rolled_back_to"] == "baseline"

        # 4. Warm parametric sweep with JSONL checkpoint + physical monotonicity
        ckpt = tmp_path / "sweep.jsonl"
        sw = eng.sweep_parameters(
            param_paths=[r"\Data\Blocks\C1\Input\BASIS_RR"],
            grid_points=[[1.5], [2.5], [4.0]],
            read_paths={"x_bz": r"\Data\Streams\TOP\Output\MOLEFRAC\MIXED\BENZENE"},
            checkpoint_jsonl=ckpt,
        )
        assert sw["executed_new"] == 3
        purities = [r["outputs"]["x_bz"] for r in sw["rows"]]
        assert purities[0] < purities[1] < purities[2]

        # 5. Standalone RadFrac & Hydraulics diagnostics on exported .rep
        rf = eng.diagnose_radfrac(arts["rep"])
        assert rf["parsed_inputs"]["nstages"] == 12
        assert rf["parsed_inputs"]["condenser_duty"] == -296580.0
        assert rf["parsed_inputs"]["reboiler_duty"] == 206626.0
        assert len(rf["stage_profiles"]) == 12
        assert rf["data_completeness"] == "complete"
        assert rf["diagnostic"]["health_score"] == 100

        # Without tray geometry/flows in .rep, hydraulics must NOT fabricate an operating point
        hyd = eng.diagnose_hydraulics(arts["rep"])
        assert hyd["status"] == "INSUFFICIENT_DATA"
        assert hyd["data_completeness"] == "insufficient_data"
        assert hyd["hydraulics_envelope"]["operating_point"] is None
        assert len(hyd["assumptions"]) >= 2
        jet = hyd["hydraulics_envelope"]["limits"]["curves_data"]["jet_flood_qv_m3_s"]
        assert jet[0] > jet[-1]  # Monotonically decreasing Fair-61 curve
        assert "Legend: J=80% Jet Flood" in hyd["ascii_diagram"]

        # With explicit real geometry + operating flows, hydraulics computes real operating_point
        hyd_full = eng.diagnose_hydraulics(
            arts["rep"],
            diameter_m=1.2,
            tray_spacing_m=0.6096,
            op_qv_m3_s=0.6,
            op_ql_m3_s=0.006,
        )
        assert hyd_full["status"] == "OK"
        assert hyd_full["data_completeness"] == "complete"
        assert hyd_full["hydraulics_envelope"]["operating_point"]["in_safe_envelope"] is True

        # 6. Legal Live COM DBNAME component verifier
        vcomp = eng.verify_components_live()
        assert vcomp["all_resolved"] is True
        assert vcomp["resolved_count"] == 2
    finally:
        eng.close_session()


def test_full_cleanroom_parity_preflight_hydraulics_ratesep_handbook_and_thermo(tmp_path: Path) -> None:
    from aspen_auto.catalog.handbook import PUBLIC_SPECIES_COUNT
    from aspen_auto.diagnostics import (
        bennett_clear_liquid_height,
        chilton_colburn_ht_coeff,
        compute_tray_operating_envelope,
        onda_1968_mass_transfer,
    )
    from aspen_auto.thermo.catalog import BUILTIN_METHOD_COUNT

    assert PUBLIC_SPECIES_COUNT == 181
    assert BUILTIN_METHOD_COUNT == 80

    eng = _make_standalone_engine(tmp_path)
    assert eng.get_block_recipe(limit=100)["total_block_types"] == 76
    assert eng.lookup_kop(limit=100)["total_decoded_models"] == 22

    # Expanded handbook + thermo regimes
    comps = eng.lookup_components(["ACETONE", "ETAC", "CUMENE", "DMF", "MEA", "CA++", "SO4--"])
    assert comps["found_count"] == 7
    assert eng.select_property_method(["HF", "H2O"])["recommended_methods"][0]["option_set"] == "ENRTL-HF"
    assert eng.select_property_method(["NACL", "NA2SO4", "H2O"], process="brine")["recommended_methods"][0]["option_set"] == "PITZER"
    assert eng.select_property_method(["MEOH", "CO2", "H2O"], pres_bar=40.0)["recommended_methods"][0]["option_set"] == "PSRK"
    assert eng.explain_property_method("PC-SAFT")["found"] is True

    # Full 5-domain Preflight physical checks (Ea underflow, K-STOIC, Ergun voidage, PSD sum, ULTANAL, CFUGE, DRYER, FLUIDBED)
    deep_bad = (
        "IN-UNITS MET\n"
        "DEF-STREAMS CONVEN ALL\n"
        "COMPONENTS\n    H2O WATER / CH4 METHANE / NA+ NA+ / CL- CL-\n"
        "PROPERTIES ENRTL-RK\n"
        "CHEMISTRY C-1\n    K-STOIC 1 0.0\n"
        "STREAM S1\n    SUBSTREAM CIPSD TEMP=25 PRES=1\n    PSD 0.2 0.2 0.2\n    ULTANAL 50 10 10\n"
        "BLOCK P1 RPLUG\n    PARAM LENGTH=5 DIAM=0.5 BED-VOIDAGE=1.2\n"
        "BLOCK FB1 FLUIDBED\n    PARAM TEMP=850 PRES=1\n"
        "BLOCK CF1 CFUGE\n    PARAM POROSITY=0.10\n"
        "BLOCK DR1 DRYER\n    PARAM CRIT-MOIST=0.05 EQ-MOIST=0.10\n"
        "REACTIONS R-1 POWERLAW\n"
        "    RATE-CON 1 PRE-EXP=1.0 ACT-ENERGY=90000\n"
    )
    pf = eng.preflight_inp_text(deep_bad, modules="all")
    codes = {f["code"] for f in pf["findings"]}
    for expected_code in (
        "ENRTL_RK_MISSING_GMENCC",
        "KSTOIC_IMPLICIT_CONCENTRATION_BASIS",
        "REACTOR_EA_EXPONENTIAL_UNDERFLOW",
        "RPLUG_INVALID_BED_VOIDAGE",
        "SOLIDS_SUBSTREAM_UNDER_CONVEN_CLASS",
        "SOLIDS_PSD_FRACTION_SUM_MISMATCH",
        "NC_ULTANAL_SUM_NOT_100",
        "FLUIDBED_UNATTACHED_REACTIONS",
        "CFUGE_POROSITY_OUT_OF_BOUNDS",
        "DRYER_CRIT_MOIST_LE_EQ_MOIST",
    ):
        assert expected_code in codes, f"Missing expected preflight code {expected_code}; got {codes}"

    # Published Bennett-83 + Fair-61 + Onda-68 + Chilton-Colburn calculators
    b83 = bennett_clear_liquid_height(weir_height_m=0.05, weir_length_m=0.72, liquid_flow_m3_s=0.005, ks_m_s=0.05)
    assert 0.02 < b83["h_cl_m"] < 0.12
    env = compute_tray_operating_envelope(diameter_m=1.2, op_qv_m3_s=0.6, op_ql_m3_s=0.006)
    assert env["operating_point"]["in_safe_envelope"] is True
    onda = onda_1968_mass_transfer(
        u_l_m_s=0.005, u_g_m_s=0.8,
        rho_l=990.0, mu_l=0.001, d_l=1.8e-9, sigma_l=0.068,
        rho_g=1.2, mu_g=1.8e-5, d_g=1.6e-5,
    )
    assert 0.1 < onda["wetted_fraction"] <= 1.0
    assert onda["k_l_m_s"] > 0 and onda["k_g_m_s"] > 0
    hg = chilton_colburn_ht_coeff(k_g_m_s=onda["k_g_m_s"], rho_g=1.2, cp_g_j_kg_k=1010.0, k_th_g=0.026, d_g=1.6e-5)
    assert hg > 0


def test_mcp_43_tool_contract_and_cli_smoke() -> None:
    async def _inspect() -> tuple[list[str], list[str], list[str]]:
        t = [x.name for x in await mcp.list_tools()]
        r = [str(x.uri) for x in await mcp.list_resources()]
        p = [x.name for x in await mcp.list_prompts()]
        return t, r, p

    tools, resources, prompts = asyncio.run(_inspect())
    assert len(tools) == 43
    assert len(resources) == 12
    assert len(prompts) == 3

    async def _read_all_resources() -> None:
        for uri in resources:
            res_items = await mcp.read_resource(uri)
            text = "".join(getattr(x, "content", str(x)) for x in res_items)
            assert text.strip() and "Knowledge file missing" not in text, f"Missing resource content for {uri}"

    asyncio.run(_read_all_resources())
    for new_tool in (
        "aspen_model_dossier",
        "aspen_session_snapshot",
        "aspen_session_diff",
        "aspen_session_rollback",
        "aspen_component_verify_live",
    ):
        assert new_tool in tools

    http_paths = {getattr(rt, "path", None) for rt in mcp.streamable_http_app(host="127.0.0.1").routes}
    assert {"/mcp", "/health", "/session/status"}.issubset(http_paths)

    runner = CliRunner()
    r = runner.invoke(cli_app, ["health", "--json"])
    assert r.exit_code == 0, r.output
    assert json.loads(r.output)["ready_offline"] is True


def test_audit_regressions_units_cid_preflight_cli_and_safe_expr(tmp_path: Path) -> None:
    from pydantic import ValidationError
    from aspen_auto.builder.ir_models import ComponentSpec
    from aspen_auto.mcp_server import aspen_flowsheet_ir_schema

    eng = _make_standalone_engine(tmp_path)

    # 1. P0-2: ReactionItem with explicit act_energy_unit emits inline <unit> tag and passes preflight under MET
    rxn_ir = {
        "meta": {"units": "MET"},
        "components": [
            {"id": "ETHANOL", "databank_name": "ETHANOL", "formula": "C2H6O"},
            {"id": "HOAC", "databank_name": "ACETIC-ACID", "formula": "C2H4O2"},
            {"id": "ETAC", "databank_name": "ETHYL-ACETATE", "formula": "C4H8O2"},
            {"id": "H2O", "databank_name": "WATER", "formula": "H2O"},
        ],
        "property_method": {"option_set": "NRTL-HOC"},
        "streams": [
            {
                "id": "FEED",
                "temp_c": 80.0,
                "pres_bar": 2.0,
                "mole_flow": 100.0,
                "mole_frac": {"ETHANOL": 0.5, "HOAC": 0.5},
            }
        ],
        "blocks": [
            {
                "id": "R1",
                "type": "RCSTR",
                "inlets": ["FEED"],
                "outlets": ["PROD"],
                "params": {"temp_c": 80.0, "pres_bar": 2.0, "vol": 2.0},
                "reactions": "R-1",
            }
        ],
        "reactions": [
            {
                "id": "R-1",
                "kind": "POWERLAW",
                "reactions": [
                    {
                        "rxn_no": 1,
                        "stoich": {"ETHANOL": -1, "HOAC": -1, "ETAC": 1, "H2O": 1},
                        "pre_exp": 1.0e5,
                        "act_energy": 5.0e7,
                        "act_energy_unit": "J/kmol",
                        "t_ref": 353.15,
                        "t_ref_unit": "K",
                    }
                ],
            }
        ],
    }
    comp = eng.compile_flowsheet(rxn_ir, run_preflight=True)
    assert "ACT-ENERGY=50000000 <J/kmol>" in comp["inp_text"]
    assert "T-REF=353.15 <K>" in comp["inp_text"]
    pf_codes = {f["code"] for f in comp["preflight"]["findings"]}
    assert "REACTOR_EA_EXPONENTIAL_UNDERFLOW" not in pf_codes

    # 2. P1-7: ComponentSpec enforces <=8-char CID limit consistently
    with pytest.raises(ValidationError):
        ComponentSpec(id="NINECHARS", databank_name="WATER")

    # 3. P1-6: Incomplete .rep stage profile coverage caps health_score below 100
    partial_rep = tmp_path / "partial.rep"
    partial_rep.write_text(
        "BLOCK: C1  MODEL: RADFRAC\n"
        "NUMBER OF STAGES 12\n"
        "*** PROFILES ***\n"
        "STAGE   TEMPERATURE   PRESSURE     HEAT DUTY    LIQUID FLOW   VAPOR FLOW\n"
        "    1     81.5         1.013       -200000.0     96.0          0.0\n"
        "   12    109.2         1.013        190000.0     52.0        144.0\n",
        encoding="utf-8",
    )
    rf_partial = eng.diagnose_radfrac(partial_rep)
    assert rf_partial["data_completeness"] == "partial"
    assert rf_partial["diagnostic"]["health_score"] < 100

    # 4. P3-14: preflight_file on directory raises friendly ValueError (not PermissionError)
    with pytest.raises(ValueError, match="directory"):
        eng.preflight_file(tmp_path)

    # 5. P3 DoS guard: safe_eval_math_expr rejects runaway exponentiation immediately
    for dos_expr in ("9**9**9", "pow(10, 500)", "1+" * 200 + "1"):
        with pytest.raises(ValueError):
            safe_eval_math_expr(dos_expr, {})

    # 6. P3-15: compact FlowsheetIR schema summary
    compact_schema = aspen_flowsheet_ir_schema(compact=True)
    assert "top_level_fields" in compact_schema
    assert len(json.dumps(compact_schema)) < 1500

    # 7. P1-8 & CLI hygiene: 22 unique CLI commands (no duplicates) + `python -m aspen_auto.cli` works
    cmd_names = [c.name or c.callback.__name__ for c in cli_app.registered_commands]
    assert len(cmd_names) == len(set(cmd_names)) == 22
    proc = subprocess.run(
        [sys.executable, "-m", "aspen_auto.cli", "health", "--json"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["ready_offline"] is True


def test_mcp_stdio_jsonrpc_handshake_smoke() -> None:
    """Spawn the real MCP server over stdio and verify JSON-RPC initialize + tools/list contract."""
    proc = subprocess.Popen(
        [sys.executable, "-m", "aspen_auto.mcp_server", "--transport", "stdio"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    assert proc.stdin is not None and proc.stdout is not None
    try:
        init_req = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "ci-smoke", "version": "1.0"},
            },
        }
        proc.stdin.write(json.dumps(init_req) + "\n")
        proc.stdin.flush()
        init_line = proc.stdout.readline()
        assert init_line, f"No response from stdio MCP server; stderr={proc.stderr.read() if proc.stderr else ''}"
        init_resp = json.loads(init_line)
        assert init_resp["result"]["serverInfo"]["name"] == "aspen-plus"

        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}) + "\n")
        proc.stdin.flush()
        list_line = proc.stdout.readline()
        list_resp = json.loads(list_line)
        assert len(list_resp["result"]["tools"]) == 43
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
