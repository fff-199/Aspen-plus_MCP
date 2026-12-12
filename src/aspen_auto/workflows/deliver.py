"""Step 9 standardized delivery packager (.bkp, .inp, .rep, CSV, multi-sheet Excel, and Audit Dossier)."""
from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path
from typing import Any


def deliver_simulation_bundle(
    engine: Any,
    output_dir: str | Path,
    *,
    model_name: str = "aspen_model",
    preflight_report: dict[str, Any] | None = None,
    run_report: dict[str, Any] | None = None,
    balance_report: dict[str, Any] | None = None,
    streams_data: dict[str, Any] | None = None,
    blocks_data: dict[str, Any] | None = None,
    assumptions: list[str] | None = None,
    export_aspen_files: bool = True,
) -> dict[str, Any]:
    """Generate a complete Step 9 engineering delivery folder (supports Chinese/spaced destination paths)."""
    out_dir = engine.config.validate_write_path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    artifacts: dict[str, str] = {}

    # 1. Export .bkp / .inp / .rep from active warm session when requested
    if export_aspen_files and engine.session_status().get("is_open"):
        bkp_path = out_dir / f"{model_name}.bkp"
        inp_path = out_dir / f"{model_name}.inp"
        rep_path = out_dir / f"{model_name}.rep"
        engine.export_session(bkp_path, kind="bkp")
        engine.export_session(inp_path, kind="inp", strip_pure_prop_table=True)
        engine.export_session(rep_path, kind="rep")
        artifacts["bkp"] = str(bkp_path)
        artifacts["inp"] = str(inp_path)
        artifacts["rep"] = str(rep_path)

        if streams_data is None:
            streams_data = engine.extract_streams(include_components=True)
        if blocks_data is None:
            blocks_data = engine.extract_blocks(include_stage_profiles=True)
        if balance_report is None:
            balance_report = engine.verify_session_balances()

    streams_map = (streams_data or {}).get("streams", {})
    s_units = (streams_data or {}).get("units", {})
    blocks_map = (blocks_data or {}).get("blocks", {})
    b_units = (blocks_data or {}).get("units", {})

    # 2. Write streams_summary.csv
    streams_csv = out_dir / "streams_summary.csv"
    all_comps = sorted(
        {
            c
            for sd in streams_map.values()
            for sub in (sd.get("substreams") or {}).values()
            for c in (sub.get("mole_frac") or {}).keys()
        }
    )
    stream_cols = [
        "Stream",
        f"Temp ({s_units.get('temp', '')})",
        f"Pres ({s_units.get('pres', '')})",
        "VFrac",
        f"MoleFlow ({s_units.get('mole_flow', '')})",
        f"MassFlow ({s_units.get('mass_flow', '')})",
        *[f"x:{c}" for c in all_comps],
    ]
    stream_rows: list[list[Any]] = []
    for sname, sd in streams_map.items():
        mf_mixed = ((sd.get("substreams") or {}).get("MIXED") or {}).get("mole_frac") or {}
        row = [
            sname,
            sd.get("temp"),
            sd.get("pres"),
            sd.get("vfrac"),
            sd.get("mole_flow"),
            sd.get("mass_flow"),
            *[mf_mixed.get(c, 0.0) for c in all_comps],
        ]
        stream_rows.append(row)

    with streams_csv.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(stream_cols)
        w.writerows(stream_rows)
    artifacts["streams_csv"] = str(streams_csv)

    # 3. Write blocks_summary.csv
    blocks_csv = out_dir / "blocks_summary.csv"
    block_cols = [
        "Block",
        "ModelType",
        "BLKSTAT",
        f"COND_DUTY ({b_units.get('COND_DUTY', '')})",
        f"REB_DUTY ({b_units.get('REB_DUTY', '')})",
        f"QCALC ({b_units.get('QCALC', '')})",
        "MOLE_D",
        "MOLE_B",
        "MOLE_RR",
        "Stages",
    ]
    block_rows: list[list[Any]] = []
    for bname, bd in blocks_map.items():
        o = bd.get("outputs", {})
        block_rows.append(
            [
                bname,
                bd.get("model_type", ""),
                o.get("BLKSTAT"),
                o.get("COND_DUTY"),
                o.get("REB_DUTY"),
                o.get("QCALC"),
                o.get("MOLE_D"),
                o.get("MOLE_B"),
                o.get("MOLE_RR"),
                len(bd.get("stage_profile", [])),
            ]
        )
    with blocks_csv.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(block_cols)
        w.writerows(block_rows)
    artifacts["blocks_csv"] = str(blocks_csv)

    # 4. Write multi-sheet Excel workbook via openpyxl (if installed)
    try:
        import openpyxl

        wb = openpyxl.Workbook()
        ws_s = wb.active
        ws_s.title = "Streams"
        ws_s.append(stream_cols)
        for r in stream_rows:
            ws_s.append(r)

        ws_b = wb.create_sheet("Blocks")
        ws_b.append(block_cols)
        for r in block_rows:
            ws_b.append(r)

        if balance_report:
            ws_bal = wb.create_sheet("Balances")
            ws_bal.append(["Check", "In", "Out", "RelErrorPct", "Passed"])
            mb = balance_report.get("mass_balance", {})
            ws_bal.append(["Total Mass", mb.get("mass_in"), mb.get("mass_out"), mb.get("rel_err_pct"), mb.get("passed")])
            for el, ed in (balance_report.get("atom_balance", {}).get("elements") or {}).items():
                ws_bal.append([f"Atom:{el}", ed.get("in"), ed.get("out"), ed.get("rel_error_pct"), ed.get("passed")])
            eb = balance_report.get("energy_balance", {})
            if eb.get("evaluated"):
                ws_bal.append(["Energy (W)", eb.get("H_in_plus_Q"), eb.get("H_out"), eb.get("rel_error_pct"), eb.get("passed")])

        xlsx_path = out_dir / "simulation_results.xlsx"
        wb.save(xlsx_path)
        artifacts["excel"] = str(xlsx_path)
    except Exception:
        pass

    # 5. Write AUDIT_AND_ASSUMPTIONS_DOSSIER.md (Step 9 engineering disclosure)
    dossier_path = out_dir / "AUDIT_AND_ASSUMPTIONS_DOSSIER.md"
    lines: list[str] = [
        f"# Aspen Plus V14 Simulation Delivery & Audit Dossier (`{model_name}`)",
        "",
        f"- **Generated At**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- **Deliverables**: {', '.join(sorted(artifacts.keys()))}",
        "",
    ]

    if run_report:
        h = run_report.get("health", {})
        lines.extend(
            [
                "## 1. Run Status & Convergence",
                f"- **Classification**: `{h.get('classification')}`",
                f"- **PER_ERROR**: `{h.get('PER_ERROR')}` | **UOSSTAT2**: `{h.get('UOSSTAT2')}` | **Elapsed**: `{run_report.get('elapsed_sec')} s`",
                f"- **Block Stats**: `{h.get('block_stats')}`",
                "",
            ]
        )

    if preflight_report:
        after = preflight_report.get("after_auto_patch") or preflight_report
        lines.extend(
            [
                "## 2. Step 5.5 Preflight & Layer-4 Silent Failure Audit",
                f"- **Initial Status**: `{preflight_report.get('overall_status')}` | **Post-Patch Status**: `{after.get('overall_status')}`",
                f"- **Modules Run**: `{preflight_report.get('modules_run')}`",
                f"- **Findings**: `{after.get('severity_counts')}`",
                "",
            ]
        )

    if balance_report:
        mb = balance_report.get("mass_balance", {})
        eb = balance_report.get("energy_balance", {})
        lines.extend(
            [
                "## 3. Independent Three-Transfer Conservation Closure",
                f"- **Overall Verdict**: `{balance_report.get('status')}`",
                f"- **Mass Balance**: in=`{mb.get('mass_in')}`, out=`{mb.get('mass_out')}`, err=`{mb.get('rel_err_pct')}%`, passed=`{mb.get('passed')}`",
                f"- **Element/Atom Balance**: passed=`{balance_report.get('atom_balance', {}).get('passed')}`",
            ]
        )
        for el, ed in (balance_report.get("atom_balance", {}).get("elements") or {}).items():
            lines.append(f"  - `{el}`: in=`{ed.get('in')}`, out=`{ed.get('out')}`, err=`{ed.get('rel_error_pct')}%`")
        if eb.get("evaluated"):
            lines.append(
                f"- **Energy Balance (SI W)**: `H_in+Q={eb.get('H_in_plus_Q')}`, `H_out={eb.get('H_out')}`, err=`{eb.get('rel_error_pct')}%`, passed=`{eb.get('passed')}`"
            )
        lines.append("")

    lines.append("## 4. Engineering Assumptions & Patched Data Disclosure")
    if assumptions:
        for a in assumptions:
            lines.append(f"- {a}")
    else:
        lines.append("- Any decrypted LocalDB BIP/PPVAL parameters injected via Step 5.5 preflight are recorded in the exported `.inp` file.")
    lines.append("")

    dossier_path.write_text("\n".join(lines), encoding="utf-8")
    artifacts["dossier_md"] = str(dossier_path)

    return {
        "output_dir": str(out_dir),
        "artifact_count": len(artifacts),
        "artifacts": artifacts,
    }
