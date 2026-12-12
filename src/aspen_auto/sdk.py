"""High-level Python SDK facade (Core 2) for code-writing agents, Jupyter, and optimizers."""
from __future__ import annotations

from pathlib import Path
import tempfile
from typing import Any, Callable

from .bridge import ReverseAspenBridge
from .builder import (
    FlowsheetCompiler,
    append_analysis_section,
    append_disable_section,
    prune_reactions_verbatim,
)
from .catalog import CatalogService
from .config import AspenAutoConfig, get_config
from .diagnostics import (
    DistillationDiagnostics,
    extract_blocks,
    extract_model_dossier,
    extract_sensitivity,
    extract_streams,
    extract_topology,
    parse_rep_file,
    parse_rep_text,
    verify_balances,
)
from .models import DeadEndReport, PreflightSummary
from .preflight import PreflightService
from .runtime import AspenRuntimeManager, bisect_inp_parse_failure
from .thermo import ThermoService
from .workflows import (
    build_and_run_flowsheet,
    calibrate_kinetics_and_size,
    deliver_simulation_bundle,
    warm_optimize_de,
    warm_parametric_sweep,
)


class AspenAuto:
    """Unified entry point to all aspen-auto services (Catalog, Thermo, Preflight, Runtime, Diagnostics)."""

    def __init__(self, config: AspenAutoConfig | None = None, *, com_factory: Any = None) -> None:
        self.config = config or get_config()
        self.bridge = ReverseAspenBridge(self.config)
        self.catalog = CatalogService(self.config, self.bridge)
        self.thermo = ThermoService(self.config, self.bridge)
        self.preflight = PreflightService(self.config, self.bridge)
        self.compiler = FlowsheetCompiler(self.config, self.preflight)
        self.runtime = AspenRuntimeManager(self.config, com_factory=com_factory)
        self.distillation = DistillationDiagnostics(self.config)

    def health(self) -> dict[str, Any]:
        return self.config.health_check()

    # ==================================================================
    # 1. Catalog & Knowledge
    # ==================================================================
    def lookup_components(self, names: list[str]) -> dict[str, Any]:
        return self.catalog.lookup_components(names)

    def lookup_schema(self, block: str | None = None, query: str | None = None, limit: int = 30) -> dict[str, Any]:
        return self.catalog.lookup_schema(block=block, query=query, limit=limit)

    def get_block_recipe(
        self,
        block_type: str | None = None,
        status: str | None = None,
        query: str | None = None,
        limit: int = 25,
    ) -> dict[str, Any]:
        return self.catalog.get_block_recipe(block_type=block_type, status=status, query=query, limit=limit)

    def lookup_kop(self, model: str | None = None, query: str | None = None, limit: int = 20) -> dict[str, Any]:
        return self.catalog.lookup_kop(model=model, query=query, limit=limit)

    def search_help(
        self,
        query: str,
        subsystem: str | None = None,
        limit: int = 10,
        examples_only: bool = False,
    ) -> dict[str, Any]:
        return self.catalog.search_help(query=query, subsystem=subsystem, limit=limit, examples_only=examples_only)

    def read_help_topic(self, topic_path: str, max_chars: int = 6000) -> dict[str, Any]:
        return self.catalog.read_help_topic(topic_path=topic_path, max_chars=max_chars)

    def check_dead_ends(self, text_or_plan: str) -> DeadEndReport:
        return self.catalog.check_dead_ends(text_or_plan)

    def list_templates(self) -> dict[str, Any]:
        return self.catalog.list_templates()

    def init_local_index(
        self,
        *,
        engine_dat_dir: str | Path | None = None,
        output_path: str | Path | None = None,
    ) -> dict[str, Any]:
        return self.catalog.init_local_index(engine_dat_dir=engine_dat_dir, output_path=output_path)

    def init_local_help_index(
        self,
        *,
        aspen_plus_root: str | Path | None = None,
        html_dirs: list[str | Path] | None = None,
        help_files: list[str | Path] | None = None,
        examples_dir: str | Path | None = None,
        output_db_path: str | Path | None = None,
        seven_zip_path: str | Path | None = None,
        include_examples_pdf: bool = True,
    ) -> dict[str, Any]:
        return self.catalog.init_local_help_index(
            aspen_plus_root=aspen_plus_root,
            html_dirs=html_dirs,
            help_files=help_files,
            examples_dir=examples_dir,
            output_db_path=output_db_path,
            seven_zip_path=seven_zip_path,
            include_examples_pdf=include_examples_pdf,
        )

    # ==================================================================
    # 2. Thermodynamics & Decryption
    # ==================================================================
    def select_property_method(
        self,
        components: list[str],
        *,
        temp_c: float = 80.0,
        temp_max_c: float | None = None,
        pres_bar: float = 1.013,
        process: str = "general",
        phases: str = "AUTO",
        nonideal: bool = False,
        top_n: int = 5,
    ) -> dict[str, Any]:
        return self.thermo.select_method(
            components,
            temp_c=temp_c,
            temp_max_c=temp_max_c,
            pres_bar=pres_bar,
            process=process,
            phases=phases,
            nonideal=nonideal,
            top_n=top_n,
        )

    def explain_property_method(self, opset: str) -> dict[str, Any]:
        return self.thermo.explain_method(opset)

    def decrypt_bips(
        self,
        components: list[str],
        opset: str,
        *,
        phases: str = "AUTO",
        noaspenpcd: bool = True,
    ) -> dict[str, Any]:
        return self.thermo.decrypt_bips(components, opset, phases=phases, noaspenpcd=noaspenpcd)

    # ==================================================================
    # 3. Unified Step 5.5 Preflight
    # ==================================================================
    def preflight_file(
        self,
        file_path: str | Path,
        *,
        modules: str = "auto",
        phases: str = "AUTO",
        emit_patch: bool = True,
        apply_patch_to: str | Path | None = None,
    ) -> PreflightSummary:
        return self.preflight.audit_file(
            file_path,
            modules=modules,
            phases=phases,
            emit_patch=emit_patch,
            apply_patch_to=apply_patch_to,
        )

    def preflight_inp_text(
        self,
        inp_text: str,
        *,
        modules: str = "auto",
        phases: str = "AUTO",
        emit_patch: bool = True,
    ) -> dict[str, Any]:
        return self.preflight.audit_inp_text(
            inp_text,
            modules=modules,
            phases=phases,
            emit_patch=emit_patch,
        )

    # --- Phase 3: Declarative Flowsheet IR Compiler & Verbatim Template Surgeon ---
    def compile_flowsheet(
        self,
        ir: dict[str, Any],
        *,
        run_preflight: bool = True,
        write_inp_to: str | Path | None = None,
    ) -> dict[str, Any]:
        return self.compiler.compile(ir, run_preflight=run_preflight, write_inp_to=write_inp_to)

    def prune_reactions(
        self,
        inp_text_or_path: str | Path,
        rxn_set_id: str,
        keep_rxn_nos: list[int],
        *,
        write_to: str | Path | None = None,
    ) -> dict[str, Any]:
        p = Path(inp_text_or_path)
        text = p.read_text(encoding="latin-1", errors="ignore") if (isinstance(inp_text_or_path, Path) or (len(str(inp_text_or_path)) < 260 and p.exists())) else str(inp_text_or_path)
        res = prune_reactions_verbatim(text, rxn_set_id, keep_rxn_nos)
        if write_to is not None:
            dest = Path(write_to).resolve()
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(res["inp_text"], encoding="utf-8")
            res["written_path"] = str(dest)
        return res

    def append_analysis(
        self,
        inp_text_or_path: str | Path,
        analysis_spec: dict[str, Any],
        *,
        write_to: str | Path | None = None,
    ) -> dict[str, Any]:
        p = Path(inp_text_or_path)
        text = p.read_text(encoding="utf-8", errors="ignore") if (isinstance(inp_text_or_path, Path) or (len(str(inp_text_or_path)) < 260 and p.exists())) else str(inp_text_or_path)
        updated = append_analysis_section(text, analysis_spec)
        out: dict[str, Any] = {"inp_text": updated, "appended_type": analysis_spec.get("type"), "appended_id": analysis_spec.get("id")}
        if write_to is not None:
            dest = Path(write_to).resolve()
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(updated, encoding="utf-8")
            out["written_path"] = str(dest)
        return out

    def disable_analysis(self, inp_text: str, kind: str, ids: list[str]) -> str:
        return append_disable_section(inp_text, kind, ids)

    # ==================================================================
    # 4. Managed Stateful STA COM Runtime
    # ==================================================================
    def open_session(
        self,
        source_file: str | Path,
        *,
        visible: bool = True,
        pre_kill_wait: float = 8.0,
        max_init_retries: int = 2,
        strip_prop_tables: bool = True,
        com_patches: list[dict[str, Any]] | None = None,
        auto_preflight_patch: bool = False,
        enforce_preflight: bool = True,
        force_kill_existing: bool | None = None,
    ) -> dict[str, Any]:
        """Open .inp/.bkp in a warm STA COM session with optional Step 5.5 preflight gate."""
        src = Path(source_file).resolve()
        preflight_rep: dict[str, Any] | None = None
        actual_file = src
        temp_patch_dir: tempfile.TemporaryDirectory[str] | None = None

        if enforce_preflight or auto_preflight_patch:
            pf = self.preflight_file(src, emit_patch=True)
            preflight_rep = pf.model_dump(mode="json")
            if pf.overall_status.value == "CRITICAL":
                if auto_preflight_patch and pf.format == "inp" and pf.patch_text:
                    stage_root = self.config.ensure_safe_stage_root()
                    temp_patch_dir = tempfile.TemporaryDirectory(prefix="pf_patch_", dir=str(stage_root))
                    patched_path = Path(temp_patch_dir.name) / "patched.inp"
                    pf_applied = self.preflight_file(src, apply_patch_to=patched_path)
                    pf_recheck = self.preflight_file(patched_path, emit_patch=False)
                    preflight_rep = {
                        "initial": pf_applied.model_dump(mode="json"),
                        "after_auto_patch": pf_recheck.model_dump(mode="json"),
                    }
                    if pf_recheck.overall_status.value == "CRITICAL" and enforce_preflight:
                        temp_patch_dir.cleanup()
                        raise RuntimeError(
                            f"Preflight still CRITICAL after auto-patch ({pf_recheck.severity_counts}). "
                            "Resolve findings or pass enforce_preflight=False to override."
                        )
                    actual_file = patched_path
                elif enforce_preflight:
                    raise RuntimeError(
                        f"Preflight CRITICAL ({pf.severity_counts}) blocked open_session for {src.name}. "
                        "Pass auto_preflight_patch=True (for .inp BIP/PPVAL patches) or enforce_preflight=False to override."
                    )

        try:
            res = self.runtime.open_session(
                actual_file,
                visible=visible,
                pre_kill_wait=pre_kill_wait,
                max_init_retries=max_init_retries,
                strip_prop_tables=strip_prop_tables,
                com_patches=com_patches,
                force_kill_existing=force_kill_existing,
            )
            res["original_source_file"] = str(src)
            if preflight_rep is not None:
                res["preflight"] = preflight_rep
            return res
        finally:
            if temp_patch_dir is not None:
                temp_patch_dir.cleanup()

    def session_status(self) -> dict[str, Any]:
        return self.runtime.status()

    def close_session(self, post_kill_wait: float = 2.0) -> dict[str, Any]:
        return self.runtime.close_session(post_kill_wait=post_kill_wait)

    def tree_get(
        self,
        paths: list[str],
        *,
        include_children: bool = False,
        max_children: int = 50,
    ) -> dict[str, Any]:
        return self.runtime.tree_get(paths, include_children=include_children, max_children=max_children)

    def tree_set(self, updates: list[dict[str, Any]]) -> dict[str, Any]:
        return self.runtime.tree_set(updates)

    def apply_com_patches(self, patches: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return self.runtime.apply_com_patches(patches)

    def run_session(self, *, reinit: bool = False, timeout_sec: float = 180.0) -> dict[str, Any]:
        return self.runtime.run_simulation(reinit=reinit, timeout_sec=timeout_sec)

    def export_session(
        self,
        dest_path: str | Path,
        *,
        kind: str = "rep",
        strip_pure_prop_table: bool = True,
    ) -> dict[str, Any]:
        k = kind.lower().strip()
        if k == "bkp":
            return self.runtime.save_as(dest_path)
        if k == "rep":
            return self.runtime.export_file(2, dest_path)
        if k == "inp":
            return self.runtime.export_file(4, dest_path, strip_pure_prop_table=strip_pure_prop_table)
        raise ValueError(f"Unsupported export kind '{kind}'. Use 'rep', 'inp', or 'bkp'.")

    def bisect_inp(
        self,
        inp_source: str | Path,
        *,
        is_text: bool = False,
        validator_fn: Callable[[str], tuple[bool, str]] | None = None,
        max_trials: int = 18,
        pre_kill_wait: float = 5.0,
    ) -> dict[str, Any]:
        text = str(inp_source) if is_text else Path(inp_source).read_text(encoding="utf-8", errors="ignore")
        return bisect_inp_parse_failure(
            text,
            validator_fn=validator_fn,
            config=self.config,
            max_trials=max_trials,
            pre_kill_wait=pre_kill_wait,
        )

    # ==================================================================
    # 5. Structured Results, Conservation & Column Diagnostics
    # ==================================================================
    def extract_topology(self) -> dict[str, Any]:
        return extract_topology(self.runtime)

    def model_dossier(self) -> dict[str, Any]:
        return extract_model_dossier(self.runtime)

    def verify_components_live(self) -> dict[str, Any]:
        """Legally verify component databank resolution (DBNAME/ANAME) directly against the open licensed Aspen Plus session."""
        dossier = self.model_dossier()
        comps = dossier.get("components", [])
        unresolved = [c["id"] for c in comps if not c.get("databank_name")]
        return {
            "verified_against": "active_licensed_aspen_session",
            "total": len(comps),
            "resolved_count": len(comps) - len(unresolved),
            "unresolved": unresolved,
            "all_resolved": len(unresolved) == 0,
            "components": comps,
        }

    def snapshot_session(self, name: str, *, note: str = "") -> dict[str, Any]:
        return self.runtime.snapshot_session(name, note=note)

    def diff_snapshots(self, snapshot_a: str, snapshot_b: str | None = None, *, max_lines: int = 120) -> dict[str, Any]:
        return self.runtime.diff_snapshots(snapshot_a, snapshot_b, max_lines=max_lines)

    def rollback_snapshot(self, name: str, *, visible: bool = True) -> dict[str, Any]:
        return self.runtime.rollback_snapshot(name, visible=visible)

    def extract_streams(
        self,
        *,
        stream_names: list[str] | None = None,
        include_components: bool = True,
    ) -> dict[str, Any]:
        return extract_streams(
            self.runtime,
            stream_names=stream_names,
            include_components=include_components,
        )

    def extract_blocks(
        self,
        *,
        block_names: list[str] | None = None,
        include_stage_profiles: bool = True,
    ) -> dict[str, Any]:
        return extract_blocks(
            self.runtime,
            block_names=block_names,
            include_stage_profiles=include_stage_profiles,
        )

    def extract_sensitivity(self, sens_id: str) -> dict[str, Any]:
        return extract_sensitivity(self.runtime, sens_id)

    def verify_session_balances(
        self,
        *,
        feed_streams: list[str] | None = None,
        product_streams: list[str] | None = None,
        formula_map: dict[str, str] | None = None,
        mass_tol_pct: float = 0.1,
        atom_tol_pct: float = 0.5,
        energy_tol_pct: float = 2.0,
    ) -> dict[str, Any]:
        """Auto-extract boundary streams & duties from active session and verify Mass, Element/Atom, and Energy."""
        if feed_streams is None or product_streams is None:
            topo = self.extract_topology()
            feeds = feed_streams if feed_streams is not None else topo["boundary_feeds"]
            prods = product_streams if product_streams is not None else topo["boundary_products"]
        else:
            feeds, prods = feed_streams, product_streams

        target_names = sorted(set(feeds) | set(prods))
        sres = self.extract_streams(stream_names=target_names, include_components=True)
        sdata = sres["streams"]
        sunits = sres.get("units", {})

        # Energy unit converter -> Watts (J/s) so HMX_FLOW and block duties are always in identical units
        def _to_watts_factor(unit_str: str | None) -> float | None:
            if not unit_str:
                return None
            u = unit_str.strip().lower().replace(" ", "")
            factors = {
                "w": 1.0,
                "watt": 1.0,
                "j/sec": 1.0,
                "j/s": 1.0,
                "kw": 1e3,
                "kj/sec": 1e3,
                "kj/s": 1e3,
                "mw": 1e6,
                "mj/sec": 1e6,
                "kj/hr": 1e3 / 3600.0,
                "mj/hr": 1e6 / 3600.0,
                "gj/hr": 1e9 / 3600.0,
                "cal/sec": 4.184,
                "cal/s": 4.184,
                "kcal/sec": 4184.0,
                "kcal/hr": 4184.0 / 3600.0,
                "gcal/hr": 4.184e9 / 3600.0,
                "mmkcal/hr": 4.184e9 / 3600.0,
                "btu/hr": 1055.05585 / 3600.0,
                "mmbtu/hr": 1.05505585e9 / 3600.0,
            }
            return factors.get(u)

        h_factor = _to_watts_factor(sunits.get("enthalpy_flow"))
        sdata_norm: dict[str, dict[str, Any]] = {}
        for sn, sd in sdata.items():
            sd_copy = dict(sd)
            if h_factor is not None and sd_copy.get("enthalpy_flow") is not None:
                sd_copy["enthalpy_flow"] = float(sd_copy["enthalpy_flow"]) * h_factor
            elif h_factor is None:
                sd_copy.pop("enthalpy_flow", None)
            sdata_norm[sn] = sd_copy

        # Collect net heat duties from blocks converted to Watts
        bres = self.extract_blocks(include_stage_profiles=False)
        bdata = bres["blocks"]
        bunits = bres.get("units", {})
        duties_w: dict[str, float] = {}
        all_duties_known = h_factor is not None
        for bname, bd in bdata.items():
            outs = bd.get("outputs", {})
            q_val: float | None = None
            q_u: str | None = None
            if outs.get("NET_DUTY") is not None:
                q_val, q_u = float(outs["NET_DUTY"]), bunits.get("NET_DUTY")
            elif outs.get("QCALC") is not None:
                q_val, q_u = float(outs["QCALC"]), bunits.get("QCALC")
            elif outs.get("COND_DUTY") is not None or outs.get("REB_DUTY") is not None:
                c_f = _to_watts_factor(bunits.get("COND_DUTY"))
                r_f = _to_watts_factor(bunits.get("REB_DUTY"))
                if c_f is not None and r_f is not None:
                    duties_w[bname] = (
                        float(outs.get("COND_DUTY") or 0.0) * c_f
                        + float(outs.get("REB_DUTY") or 0.0) * r_f
                    )
                    continue
                all_duties_known = False
                continue
            if q_val is not None:
                qf = _to_watts_factor(q_u)
                if qf is not None:
                    duties_w[bname] = q_val * qf
                else:
                    all_duties_known = False

        if not all_duties_known:
            for sd_copy in sdata_norm.values():
                sd_copy.pop("enthalpy_flow", None)

        res = verify_balances(
            sdata_norm,
            feeds,
            prods,
            block_duties=duties_w if (all_duties_known and duties_w) else None,
            formula_map=formula_map,
            mass_tol_pct=mass_tol_pct,
            atom_tol_pct=atom_tol_pct,
            energy_tol_pct=energy_tol_pct,
        )
        res["topology"] = {"boundary_feeds": feeds, "boundary_products": prods}
        res["energy_units_normalized_to"] = "W" if (all_duties_known and duties_w) else None
        return res

    def diagnose_rep(self, rep_path: str | Path | None = None, *, rep_text: str | None = None) -> dict[str, Any]:
        if rep_text is not None:
            return parse_rep_text(rep_text)
        if rep_path is not None:
            return parse_rep_file(rep_path)
        stage_root = self.config.ensure_safe_stage_root()
        with tempfile.TemporaryDirectory(prefix="rep_diag_", dir=str(stage_root)) as td:
            out_rep = Path(td) / "active.rep"
            self.runtime.export_file(2, out_rep)
            return parse_rep_file(out_rep)

    def diagnose_radfrac(
        self,
        rep_path: str | Path | None = None,
        *,
        block: str | None = None,
        include_telemetry: bool = True,
    ) -> dict[str, Any]:
        return self.distillation.diagnose_radfrac(
            rep_path,
            block=block,
            include_telemetry=include_telemetry,
            runtime=self.runtime if rep_path is None else None,
        )

    def diagnose_vlle(self, rep_path: str | Path | None = None, *, block: str | None = None) -> dict[str, Any]:
        return self.distillation.diagnose_vlle(
            rep_path,
            block=block,
            runtime=self.runtime if rep_path is None else None,
        )

    def diagnose_hydraulics(
        self,
        rep_path: str | Path | None = None,
        *,
        block: str | None = None,
        diameter_m: float | None = None,
        tray_spacing_m: float | None = None,
        op_qv_m3_s: float | None = None,
        op_ql_m3_s: float | None = None,
    ) -> dict[str, Any]:
        return self.distillation.diagnose_hydraulics(
            rep_path,
            block=block,
            diameter_m=diameter_m,
            tray_spacing_m=tray_spacing_m,
            op_qv_m3_s=op_qv_m3_s,
            op_ql_m3_s=op_ql_m3_s,
            runtime=self.runtime if rep_path is None else None,
        )

    def diagnose_ratesep(self, rep_path: str | Path | None = None, *, block: str | None = None) -> dict[str, Any]:
        return self.distillation.diagnose_ratesep(
            rep_path,
            block=block,
            runtime=self.runtime if rep_path is None else None,
        )

    # --- Phase 4: High-Order Autonomous Workflows & Step 9 Delivery ---
    def build_and_run(
        self,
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
        return build_and_run_flowsheet(
            self,
            flowsheet_ir,
            max_repair_rounds=max_repair_rounds,
            deliver_dir=deliver_dir,
            model_name=model_name,
            visible=visible,
            pre_kill_wait=pre_kill_wait,
            close_after=close_after,
            enforce_preflight=enforce_preflight,
            assumptions=assumptions,
        )

    def calibrate_kinetics(
        self,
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
        return calibrate_kinetics_and_size(
            self,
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

    def sweep_parameters(
        self,
        *,
        param_paths: list[str],
        grid_points: list[list[float]],
        read_paths: dict[str, str],
        checkpoint_jsonl: str | Path | None = None,
        csv_out: str | Path | None = None,
        reinit: bool = True,
        timeout_sec: float = 120.0,
    ) -> dict[str, Any]:
        return warm_parametric_sweep(
            self,
            param_paths=param_paths,
            grid_points=grid_points,
            read_paths=read_paths,
            checkpoint_jsonl=checkpoint_jsonl,
            csv_out=csv_out,
            reinit=reinit,
            timeout_sec=timeout_sec,
        )

    def optimize_de(
        self,
        *,
        param_paths: list[str],
        bounds: list[tuple[float, float]],
        read_paths: dict[str, str],
        objective_expr: str,
        direction: str = "minimize",
        maxiter: int = 8,
        popsize: int = 4,
        seed: int = 42,
        checkpoint_jsonl: str | Path | None = None,
    ) -> dict[str, Any]:
        return warm_optimize_de(
            self,
            param_paths=param_paths,
            bounds=bounds,
            read_paths=read_paths,
            objective_expr=objective_expr,
            direction=direction,
            maxiter=maxiter,
            popsize=popsize,
            seed=seed,
            checkpoint_jsonl=checkpoint_jsonl,
        )

    def deliver_bundle(
        self,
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
        return deliver_simulation_bundle(
            self,
            output_dir,
            model_name=model_name,
            preflight_report=preflight_report,
            run_report=run_report,
            balance_report=balance_report,
            streams_data=streams_data,
            blocks_data=blocks_data,
            assumptions=assumptions,
            export_aspen_files=export_aspen_files,
        )
