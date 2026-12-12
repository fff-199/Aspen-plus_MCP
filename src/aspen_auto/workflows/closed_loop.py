"""Closed-loop build-and-run orchestration with 3-round fault repair and empirical kinetics calibration."""
from __future__ import annotations

from pathlib import Path
import tempfile
from typing import Any

from .deliver import deliver_simulation_bundle


def build_and_run_flowsheet(
    engine: Any,
    flowsheet_ir: dict[str, Any],
    *,
    max_repair_rounds: int = 3,
    deliver_dir: str | Path | None = None,
    model_name: str = "aspen_model",
    visible: bool = True,
    pre_kill_wait: float = 8.0,
    close_after: bool = True,
    enforce_preflight: bool = True,
    assumptions: list[str] | None = None,
) -> dict[str, Any]:
    """End-to-end closed-loop workflow: IR compile -> preflight/patch -> COM open -> Run2 -> <=3 repair rounds -> balances -> deliver."""
    stage_root = engine.config.ensure_safe_stage_root()
    tmp_ctx = tempfile.TemporaryDirectory(prefix="wf_build_", dir=str(stage_root))
    compiled_inp = Path(tmp_ctx.name) / f"{model_name}.inp"

    try:
        comp = engine.compile_flowsheet(flowsheet_ir, run_preflight=True, write_inp_to=compiled_inp)
        opened = engine.open_session(
            compiled_inp,
            enforce_preflight=enforce_preflight,
            auto_preflight_patch=True,
            com_patches=comp.get("com_patch_plan"),
            visible=visible,
            pre_kill_wait=pre_kill_wait,
        )

        repair_log: list[dict[str, Any]] = []
        run_res: dict[str, Any] | None = None
        rep_diag: dict[str, Any] | None = None

        for attempt in range(1, max_repair_rounds + 2):
            run_res = engine.run_session(reinit=(attempt > 1), timeout_sec=180.0)
            cls = run_res["health"]["classification"]
            if cls in ("CONVERGED", "CONVERGED_WITH_INFO", "CONVERGED_WITH_WARNINGS"):
                break
            if attempt > max_repair_rounds:
                break

            # Diagnose .rep and apply targeted automatic repair heuristics
            rep_diag = engine.diagnose_rep()
            applied_actions: list[str] = []
            codes = {s["code"] for s in rep_diag.get("repair_suggestions", [])}

            # Heuristic 1: Liquid RCSTR missing PHASE='L'
            if "LAYER_3_PHASE_MISMATCH" in codes:
                for blk in flowsheet_ir.get("blocks", []):
                    if str(blk.get("type", "")).upper() == "RCSTR":
                        engine.apply_com_patches([{"kind": "rcstr_phase", "block": blk["id"], "phase": "L"}])
                        applied_actions.append(f"Set RCSTR {blk['id']} PHASE='L'")

            # Heuristic 2: RadFrac convergence failure -> bump MAXOL / try NEWTON on retry >= 2
            if "LAYER_3_CONVERGENCE" in codes or not applied_actions:
                for blk in flowsheet_ir.get("blocks", []):
                    if str(blk.get("type", "")).upper() == "RADFRAC":
                        bid = blk["id"]
                        updates = [{"path": rf"\Data\Blocks\{bid}\Input\MAXOL", "value": 80}]
                        if attempt >= 2:
                            updates.append({"path": rf"\Data\Blocks\{bid}\Input\ALGORITHM", "value": "NEWTON"})
                        engine.tree_set(updates)
                        applied_actions.append(f"Tuned RadFrac {bid} MAXOL=80" + (" ALGORITHM=NEWTON" if attempt >= 2 else ""))

            if not applied_actions:
                applied_actions.append("Reinit() clean solver retry")

            repair_log.append(
                {
                    "attempt": attempt,
                    "health_before": run_res["health"],
                    "rep_status": rep_diag.get("status"),
                    "actions": applied_actions,
                }
            )

        assert run_res is not None
        balances = engine.verify_session_balances()
        delivery: dict[str, Any] | None = None
        if deliver_dir is not None:
            delivery = deliver_simulation_bundle(
                engine,
                deliver_dir,
                model_name=model_name,
                preflight_report=comp.get("preflight"),
                run_report=run_res,
                balance_report=balances,
                assumptions=assumptions,
            )

        return {
            "status": run_res["health"]["classification"],
            "converged": run_res["health"]["classification"] in ("CONVERGED", "CONVERGED_WITH_INFO", "CONVERGED_WITH_WARNINGS"),
            "compile": {
                "auto_patched_bips": comp["auto_patched_bips"],
                "com_patch_count": len(comp.get("com_patch_plan", [])),
                "preflight_status": (comp.get("preflight") or {}).get("after_auto_patch", comp.get("preflight") or {}).get("overall_status"),
            },
            "open": {"elapsed_sec": opened.get("elapsed_sec"), "com_patches_applied": len(opened.get("com_patches_applied", []))},
            "run": run_res,
            "repair_rounds_used": len(repair_log),
            "repair_log": repair_log,
            "balances": balances,
            "delivery": delivery,
        }
    finally:
        if close_after:
            try:
                engine.close_session(post_kill_wait=2.0)
            except Exception:
                pass
        tmp_ctx.cleanup()


def calibrate_kinetics_and_size(
    engine: Any,
    *,
    block_id: str,
    rxn_set_id: str,
    rxn_no: int = 1,
    inlet_stream: str,
    outlet_stream: str,
    limiting_comp: str,
    target_conversion: float | None = None,
    residence_time_hr: float | None = None,
    max_iter: int = 4,
) -> dict[str, Any]:
    """Empirical warm-session RCSTR residence-time sizing (VOL = Q_liq * tau) and/or PRE-EXP calibration."""
    steps: list[dict[str, Any]] = []
    vol_path = rf"\Data\Blocks\{block_id}\Input\VOL"
    pre_exp_path = rf"\Data\Reactions\Reactions\{rxn_set_id}\Input\PRE_EXP\{rxn_no}"

    # Optional residence-time sizing pass
    if residence_time_hr is not None:
        engine.run_session(reinit=True)
        s_out = engine.extract_streams(stream_names=[outlet_stream], include_components=False)
        vf = s_out["streams"].get(outlet_stream, {}).get("vol_flow")
        vu = (s_out.get("units") or {}).get("vol_flow", "").lower()
        if vf is not None:
            # Convert volumetric flow to m3/hr (Aspen MET VOL is m3 or cum)
            q_m3_hr = float(vf)
            if "l/min" in vu:
                q_m3_hr = float(vf) * 0.06
            elif "l/hr" in vu:
                q_m3_hr = float(vf) * 1e-3
            elif "cum/sec" in vu or "m3/sec" in vu:
                q_m3_hr = float(vf) * 3600.0
            new_vol = round(q_m3_hr * float(residence_time_hr), 6)
            engine.tree_set([{"path": vol_path, "value": new_vol}])
            steps.append({"step": "size_volume", "q_m3_hr": round(q_m3_hr, 6), "tau_hr": residence_time_hr, "set_vol": new_vol})

    # Optional empirical PRE-EXP calibration toward target conversion (secant/proportional damped update)
    final_conv: float | None = None
    if target_conversion is not None:
        cid = limiting_comp.upper()
        for it in range(1, max_iter + 1):
            engine.run_session(reinit=True)
            st = engine.extract_streams(stream_names=[inlet_stream, outlet_stream], include_components=True)["streams"]
            n_in = float(st[inlet_stream]["substreams"]["MIXED"]["mole_flow"].get(cid, 0.0))
            n_out = float(st[outlet_stream]["substreams"]["MIXED"]["mole_flow"].get(cid, 0.0))
            conv = (n_in - n_out) / max(n_in, 1e-12)
            final_conv = conv
            cur_k_node = engine.tree_get([pre_exp_path])["nodes"].get(pre_exp_path, {})
            cur_k = float(cur_k_node.get("value") or 1.0)
            steps.append({"iter": it, "pre_exp": cur_k, "conversion": round(conv, 5), "target": target_conversion})
            if abs(conv - target_conversion) <= 0.005:
                break
            # Damped ratio update (CSTR Damkohler scaling: X/(1-X) ~ k*tau)
            ratio_cur = max(conv, 1e-4) / max(1.0 - conv, 1e-4)
            ratio_tgt = max(target_conversion, 1e-4) / max(1.0 - target_conversion, 1e-4)
            scale = max(0.2, min(5.0, (ratio_tgt / ratio_cur) ** 0.7))
            engine.tree_set([{"path": pre_exp_path, "value": cur_k * scale}])

    return {
        "block_id": block_id,
        "rxn_set_id": rxn_set_id,
        "final_conversion": round(final_conv, 5) if final_conv is not None else None,
        "steps": steps,
    }
