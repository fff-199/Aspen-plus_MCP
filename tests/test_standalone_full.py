"""Comprehensive cross-platform standalone + Fake COM + Security + 42-tool MCP test suite (0 Aspen required)."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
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
    eng = _make_standalone_engine(tmp_path)
    idx_res = eng.init_local_index(engine_dat_dir=fake_dat)
    assert idx_res["indexed"] is True
    assert idx_res["total_variables"] == 2
    sch = eng.lookup_schema(block="RADFRAC", query="COND_DUTY")
    assert sch["source"] == "local_xml_index"
    assert sch["returned_variables"] == 1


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

        # 2. One-call panoramic Model Dossier
        dossier = eng.model_dossier()
        assert dossier["property_method"] == "NRTL"
        assert dossier["component_count"] == 2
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
        hyd = eng.diagnose_hydraulics(arts["rep"])
        assert len(hyd["fair61_envelope_curve"]["flv"]) > 3
    finally:
        eng.close_session()


def test_mcp_42_tool_contract_and_cli_smoke() -> None:
    async def _inspect() -> tuple[list[str], list[str], list[str]]:
        t = [x.name for x in await mcp.list_tools()]
        r = [str(x.uri) for x in await mcp.list_resources()]
        p = [x.name for x in await mcp.list_prompts()]
        return t, r, p

    tools, resources, prompts = asyncio.run(_inspect())
    assert len(tools) == 42
    assert len(resources) == 4
    assert len(prompts) == 3
    for new_tool in ("aspen_model_dossier", "aspen_session_snapshot", "aspen_session_diff", "aspen_session_rollback"):
        assert new_tool in tools

    runner = CliRunner()
    r = runner.invoke(cli_app, ["health", "--json"])
    assert r.exit_code == 0, r.output
    assert json.loads(r.output)["ready_offline"] is True
