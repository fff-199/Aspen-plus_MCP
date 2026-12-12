"""Deterministic Flowsheet IR -> Aspen Plus V14 .inp + COM-patch plan compiler."""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from ..config import AspenAutoConfig, get_config
from ..diagnostics.balances import parse_chemical_formula
from ..preflight import PreflightService
from .ir_models import (
    AnalysisSpec,
    BlockSpec,
    FlowsheetIR,
    PortRef,
    ReactionSetSpec,
    StreamSpec,
)


def _norm_port(item: str | PortRef) -> PortRef:
    if isinstance(item, PortRef):
        return item
    return PortRef(stream=item.strip().upper())


def _fmt_num(v: Any) -> str:
    if isinstance(v, bool):
        return "YES" if v else "NO"
    if isinstance(v, float):
        return f"{v:.10g}"
    return str(v)


def _format_fortran_col7(line: str) -> str:
    """Ensure CALCULATOR Fortran statement starts at column 7 (`F      stmt`, 5 spaces after 'F')."""
    s = line.rstrip()
    if not s:
        return "F C"
    up = s.lstrip()
    if s.startswith("F      ") or s.startswith("F C") or s.startswith("F *"):
        return s
    if s.startswith("F ") and len(s) > 2:
        stmt = s[1:].lstrip()
        return f"F      {stmt}"
    if up.startswith(("C ", "* ", "!")):
        return f"F C {up[1:].strip()}"
    return f"F      {up}"


def emit_analysis_section(spec: AnalysisSpec) -> list[str]:
    """Emit verified Aspen Plus .inp sentences for any of the 6 supported analysis/control objects."""
    lines: list[str] = []
    t = spec.type

    if t == "SENSITIVITY":
        lines.append(f"SENSITIVITY {spec.id}")
        for d in spec.defines:
            lines.append(f"    DEFINE {d}")
        for tab in spec.tabulates:
            lines.append(f"    TABULATE {tab}")
        for v in spec.varies:
            v_expr = v.get("expr") or v.get("vary")
            if not v_expr:
                raise ValueError(f"SENSITIVITY {spec.id} vary entry missing 'expr'.")
            lines.append(f"    VARY {v_expr}")
            if "list" in v and v["list"] is not None:
                vals = " ".join(_fmt_num(x) for x in v["list"])
                lines.append(f"    RANGE LIST={vals}")
            elif "lower" in v and "upper" in v:
                parts = [f"LOWER={_fmt_num(v['lower'])}", f"UPPER={_fmt_num(v['upper'])}"]
                if "incr" in v and v["incr"] is not None:
                    parts.append(f"INCR={_fmt_num(v['incr'])}")
                elif "npoint" in v and v["npoint"] is not None:
                    parts.append(f"NPOINT={int(v['npoint'])}")
                lines.append("    RANGE " + " ".join(parts))

    elif t == "DESIGN-SPEC":
        lines.append(f"DESIGN-SPEC {spec.id}")
        for d in spec.defines:
            lines.append(f"    DEFINE {d}")
        if spec.spec_var is not None and spec.spec_target is not None:
            lines.append(f'    SPEC "{spec.spec_var}" TO "{spec.spec_target}"')
            lines.append(f'    TOL-SPEC "{spec.spec_tol}"')
        for v in spec.varies:
            lines.append(f"    VARY {v['expr']}")
            if "lower" in v and "upper" in v:
                lines.append(f'    LIMITS "{v["lower"]}" "{v["upper"]}"')

    elif t == "OPTIMIZATION":
        lines.append(f"OPTIMIZATION {spec.id}")
        for d in spec.defines:
            lines.append(f"    DEFINE {d}")
        if spec.objective:
            lines.append(f'    {spec.direction} "{spec.objective}"')
        for v in spec.varies:
            lines.append(f"    VARY {v['expr']}")
            if "lower" in v and "upper" in v:
                lines.append(f'    LIMITS "{v["lower"]}" "{v["upper"]}"')

    elif t == "CALCULATOR":
        lines.append(f"CALCULATOR {spec.id}")
        for d in spec.defines:
            lines.append(f"    DEFINE {d}")
        # Playbook rule: Fortran F statements precede READ-VARS / WRITE-VARS and start at column 7!
        for fln in spec.fortran_lines:
            lines.append(_format_fortran_col7(fln))
        if spec.read_vars:
            lines.append("    READ-VARS " + " ".join(spec.read_vars))
        if spec.write_vars:
            lines.append("    WRITE-VARS " + " ".join(spec.write_vars))

    elif t == "CONVERGENCE":
        lines.append(f"CONVERGENCE {spec.id} {spec.conv_method.upper()}")
        for tear in spec.tears:
            lines.append(f"    TEAR {tear.strip().upper()}")

    elif t == "PROP-TABLE":
        lines.append(f"PROP-TABLE {spec.id} {spec.prop_table_kind.upper()}")

    for extra in spec.raw_lines:
        lines.append(extra if extra.startswith(" ") else f"    {extra}")
    return lines


def _emit_stream(st: StreamSpec) -> list[str]:
    lines = [f"STREAM {st.id}"]
    sub_parts = [f"SUBSTREAM {st.substream.upper()}"]
    if st.temp_c is not None:
        sub_parts.append(f"TEMP={_fmt_num(st.temp_c)}")
    if st.pres_bar is not None:
        sub_parts.append(f"PRES={_fmt_num(st.pres_bar)}")
    if st.vfrac is not None:
        sub_parts.append(f"VFRAC={_fmt_num(st.vfrac)}")
    if st.mole_flow is not None:
        sub_parts.append(f"MOLE-FLOW={_fmt_num(st.mole_flow)}")
    if st.mass_flow is not None:
        sub_parts.append(f"MASS-FLOW={_fmt_num(st.mass_flow)}")
    lines.append("    " + " ".join(sub_parts))

    if st.mole_frac:
        pairs = " / ".join(f"{c.upper()} {_fmt_num(v)}" for c, v in st.mole_frac.items())
        lines.append(f"    MOLE-FRAC {pairs}")
    if st.mass_frac:
        pairs = " / ".join(f"{c.upper()} {_fmt_num(v)}" for c, v in st.mass_frac.items())
        lines.append(f"    MASS-FRAC {pairs}")
    if st.comp_mole_flow:
        pairs = " / ".join(f"{c.upper()} {_fmt_num(v)}" for c, v in st.comp_mole_flow.items())
        lines.append(f"    MOLE-FLOW {pairs}")
    if st.comp_mass_flow:
        pairs = " / ".join(f"{c.upper()} {_fmt_num(v)}" for c, v in st.comp_mass_flow.items())
        lines.append(f"    MASS-FLOW {pairs}")
    for ex in st.extra_lines:
        lines.append(ex if ex.startswith(" ") else f"    {ex}")
    return lines


def _emit_block(blk: BlockSpec) -> tuple[list[str], list[dict[str, Any]]]:
    """Emit verified .inp paragraph for any of the 25 core blocks (+ raw passthrough) and any required COM patches."""
    lines = [f"BLOCK {blk.id} {blk.type}"]
    auto_patches: list[dict[str, Any]] = []
    p = {k.lower(): v for k, v in blk.params.items()}
    bt = blk.type

    def _param_line(mapping: list[tuple[str, str]]) -> str | None:
        parts = []
        for py_key, asp_key in mapping:
            if py_key in p and p[py_key] is not None:
                parts.append(f"{asp_key}={_fmt_num(p[py_key])}")
        return ("    PARAM " + " ".join(parts)) if parts else None

    if bt == "MIXER":
        ln = _param_line([("pres_bar", "PRES"), ("pres", "PRES"), ("nphase", "NPHASE")])
        if ln:
            lines.append(ln)

    elif bt in ("HEATER", "FLASH2"):
        ln = _param_line(
            [
                ("temp_c", "TEMP"),
                ("temp", "TEMP"),
                ("pres_bar", "PRES"),
                ("pres", "PRES"),
                ("vfrac", "VFRAC"),
                ("duty", "DUTY"),
            ]
        )
        if ln:
            lines.append(ln)

    elif bt == "PUMP":
        ln = _param_line([("pres_bar", "PRES"), ("pres", "PRES"), ("delp", "DELP"), ("eff", "EFF")])
        if ln:
            lines.append(ln)

    elif bt == "FSPLIT":
        fracs = p.get("fracs") or p.get("frac") or {}
        if isinstance(fracs, dict):
            for sname, val in fracs.items():
                lines.append(f"    FRAC {sname.upper()} {_fmt_num(val)}")

    elif bt == "RSTOIC":
        ln = _param_line([("temp_c", "TEMP"), ("temp", "TEMP"), ("pres_bar", "PRES"), ("pres", "PRES"), ("duty", "DUTY")])
        if ln:
            lines.append(ln)
        for idx, rxn in enumerate(p.get("reactions", []), 1):
            rno = rxn.get("rxn_no", idx)
            sub = rxn.get("substream", "MIXED")
            stoich_str = " / ".join(f"{c.upper()} {_fmt_num(v)}" for c, v in rxn["stoich"].items())
            lines.append(f"    STOIC {rno} {sub} {stoich_str}")
            if "conv_comp" in rxn and "conv" in rxn:
                lines.append(f"    CONV {rno} {sub} {rxn['conv_comp'].upper()} {_fmt_num(rxn['conv'])}")

    elif bt == "RCSTR":
        ln = _param_line(
            [
                ("temp_c", "TEMP"),
                ("temp", "TEMP"),
                ("pres_bar", "PRES"),
                ("pres", "PRES"),
                ("vol", "VOL"),
                ("duty", "DUTY"),
                ("catwt", "CATWT"),
                ("cat_present", "CAT-PRESENT"),
            ]
        )
        if ln:
            lines.append(ln)
        if blk.reactions:
            lines.append(f"    REACTIONS RXN-IDS={blk.reactions.upper()}")
        # Liquid-phase RCSTR cannot be expressed cleanly via SPEC-PHASE in .inp -> emit COM patch!
        phase = p.get("phase")
        if phase:
            auto_patches.append({"kind": "rcstr_phase", "block": blk.id, "phase": str(phase).upper()})

    elif bt == "RPLUG":
        ln = _param_line(
            [
                ("type", "TYPE"),
                ("length", "LENGTH"),
                ("diam", "DIAM"),
                ("pres_bar", "PRES"),
                ("pres", "PRES"),
                ("temp_c", "TEMP"),
                ("temp", "TEMP"),
                ("npoint", "NPOINT"),
                ("catwt", "CATWT"),
                ("bed_voidage", "BED-VOIDAGE"),
            ]
        )
        if ln:
            lines.append(ln)
        if blk.reactions:
            lines.append(f"    REACTIONS RXN-IDS={blk.reactions.upper()}")

    elif bt == "RGIBBS":
        ln = _param_line([("pres_bar", "PRES"), ("pres", "PRES"), ("temp_c", "TEMP"), ("temp", "TEMP"), ("duty", "DUTY")])
        if ln:
            lines.append(ln)
        prods = p.get("products") or p.get("prod") or []
        if prods:
            lines.append("    PROD " + " / ".join(str(c).upper() for c in prods))

    elif bt == "RYIELD":
        ln = _param_line([("temp_c", "TEMP"), ("temp", "TEMP"), ("pres_bar", "PRES"), ("pres", "PRES")])
        if ln:
            lines.append(ln)
        if "mass_yield" in p:
            pairs = " / ".join(f"{c.upper()} {_fmt_num(v)}" for c, v in p["mass_yield"].items())
            lines.append(f"    MASS-YIELD MIXED {pairs}")
        if "mole_yield" in p:
            pairs = " / ".join(f"{c.upper()} {_fmt_num(v)}" for c, v in p["mole_yield"].items())
            lines.append(f"    MOLE-YIELD MIXED {pairs}")

    elif bt in ("REQUIL", "RBATCH"):
        ln = _param_line([("temp_c", "TEMP"), ("temp", "TEMP"), ("pres_bar", "PRES"), ("pres", "PRES"), ("vol", "VOL")])
        if ln:
            lines.append(ln)
        if blk.reactions:
            lines.append(f"    REACTIONS RXN-IDS={blk.reactions.upper()}")

    elif bt == "RADFRAC":
        nstages = int(p.get("nstages") or p.get("nstage") or 20)
        param_parts = [f"NSTAGE={nstages}"]
        if p.get("algorithm"):
            param_parts.append(f"ALGORITHM={str(p['algorithm']).upper()}")
        if p.get("maxol"):
            param_parts.append(f"MAXOL={int(p['maxol'])}")
        lines.append("    PARAM " + " ".join(param_parts))

        cfg_parts = [f"CONDENSER={str(p.get('condenser', 'TOTAL')).upper()}"]
        if p.get("reboiler") and str(p["reboiler"]).upper() != "KETTLE":
            cfg_parts.append(f"REBOILER={str(p['reboiler']).upper()}")
        lines.append("    COL-CONFIG " + " ".join(cfg_parts))

        # Feeds & Products from PortRef inlets/outlets
        feed_entries = []
        for inf in blk.inlets:
            pr = _norm_port(inf)
            stg = pr.stage if pr.stage is not None else max(2, nstages // 2)
            feed_entries.append(f"{pr.stream} {stg} {pr.convention.upper()}")
        if feed_entries:
            lines.append("    FEEDS " + " / ".join(feed_entries))

        prod_entries = []
        for idx, outf in enumerate(blk.outlets):
            pr = _norm_port(outf)
            stg = pr.stage if pr.stage is not None else (1 if idx == 0 else nstages)
            ph = (pr.phase or "L").upper()
            prod_entries.append(f"{pr.stream} {stg} {ph}")
        if prod_entries:
            lines.append("    PRODUCTS " + " / ".join(prod_entries))

        p_top = p.get("p_top_bar", p.get("p_spec", 1.01325))
        lines.append(f"    P-SPEC 1 {_fmt_num(p_top)}")
        if p.get("p_bot_bar") is not None:
            lines.append(f"    P-SPEC {nstages} {_fmt_num(p['p_bot_bar'])}")

        cs_parts = []
        for pyk, aspk in (
            ("mole_d", "MOLE-D"),
            ("mass_d", "MASS-D"),
            ("mole_b", "MOLE-B"),
            ("mass_b", "MASS-B"),
            ("mole_rr", "MOLE-RR"),
            ("mass_rr", "MASS-RR"),
            ("q1", "Q1"),
            ("qn", "QN"),
        ):
            if pyk in p and p[pyk] is not None:
                cs_parts.append(f"{aspk}={_fmt_num(p[pyk])}")
        if cs_parts:
            lines.append("    COL-SPECS " + " ".join(cs_parts))

        # Optional column internal SPEC / VARY
        for sp in p.get("specs", []):
            lines.append(f"    SPEC {sp}")
        for vy in p.get("varies", []):
            lines.append(f"    VARY {vy}")
        if blk.reactions:
            lines.append(f"    REAC-STAGES {p.get('reac_stage_start', 2)} {p.get('reac_stage_end', nstages - 1)} {blk.reactions.upper()}")

    elif bt == "HEATX":
        ln = _param_line(
            [
                ("delt_cold", "DELT-COLD"),
                ("delt_hot", "DELT-HOT"),
                ("t_hot", "T-HOT"),
                ("t_cold", "T-COLD"),
                ("vfrac_hot", "VFRAC-HOT"),
                ("vfrac_cold", "VFRAC-COLD"),
                ("calc_type", "CALC-TYPE"),
                ("calc_method", "CALC-METHOD"),
                ("pres_hot", "PRES-HOT"),
                ("pres_cold", "PRES-COLD"),
            ]
        )
        if ln:
            lines.append(ln)
        if "hot_in" in p and "cold_in" in p:
            lines.append(f"    FEEDS HOT={p['hot_in'].upper()} COLD={p['cold_in'].upper()}")
        if "hot_out" in p:
            lines.append(f"    OUTLETS-HOT {p['hot_out'].upper()}")
        if "cold_out" in p:
            lines.append(f"    OUTLETS-COLD {p['cold_out'].upper()}")

    elif bt in ("COMPR", "MCOMPR"):
        ln = _param_line(
            [
                ("type", "TYPE"),
                ("nstage", "NSTAGE"),
                ("pres_bar", "PRES"),
                ("pres", "PRES"),
                ("pratio", "PRATIO"),
                ("seff", "SEFF"),
                ("meff", "MEFF"),
            ]
        )
        if ln:
            lines.append(ln)

    elif bt == "PIPE":
        ln = _param_line([("length", "LENGTH"), ("diam", "DIAM"), ("roughness", "ROUGHNESS")])
        if ln:
            lines.append(ln)

    elif bt == "DECANTER":
        ln = _param_line([("temp_c", "TEMP"), ("temp", "TEMP"), ("pres_bar", "PRES"), ("pres", "PRES"), ("l2_comps", "L2-COMPS")])
        if ln:
            lines.append(ln)

    elif bt == "EXTRACT":
        ln = _param_line([("nstage", "NSTAGE"), ("nstages", "NSTAGE")])
        if ln:
            lines.append(ln)

    elif bt in ("CRUSHER", "SCREEN", "CYCLONE", "FLUIDBED", "DRYER", "CFUGE"):
        # Generic param emitter for solids/PSD verified family
        generic_parts = []
        for k, v in blk.params.items():
            if v is not None and not isinstance(v, (dict, list)):
                asp_k = k.upper().replace("_", "-")
                generic_parts.append(f"{asp_k}={_fmt_num(v)}")
        if generic_parts:
            lines.append("    PARAM " + " ".join(generic_parts))
        if blk.reactions:
            lines.append(f"    REACTIONS RXN-ID={blk.reactions.upper()}")

    else:
        # Generic fallback for the remaining 49 block types
        generic_parts = []
        for k, v in blk.params.items():
            if v is not None and not isinstance(v, (dict, list)):
                asp_k = k.upper().replace("_", "-")
                generic_parts.append(f"{asp_k}={_fmt_num(v)}")
        if generic_parts:
            lines.append("    PARAM " + " ".join(generic_parts))
        if blk.reactions:
            lines.append(f"    REACTIONS RXN-IDS={blk.reactions.upper()}")

    for ex in blk.extra_sentences:
        lines.append(ex if ex.startswith(" ") else f"    {ex}")
    return lines, auto_patches


def _check_reaction_atom_balance(
    rset: ReactionSetSpec,
    formula_map: dict[str, str],
) -> list[str]:
    """Verify element conservation on every STOIC reaction before emitting .inp (prevents COM 2041)."""
    errors: list[str] = []
    for rxn in rset.reactions:
        el_sum: dict[str, float] = defaultdict(float)
        unmapped: list[str] = []
        for cid, coeff in rxn.stoich.items():
            parsed = parse_chemical_formula(cid, formula_map=formula_map)
            if parsed is None:
                unmapped.append(cid)
                continue
            for el, cnt in parsed.items():
                el_sum[el] += float(coeff) * cnt
        if unmapped:
            continue
        imbalanced = {el: round(val, 6) for el, val in el_sum.items() if abs(val) > 1e-4}
        if imbalanced:
            errors.append(
                f"Reaction {rset.id}#{rxn.rxn_no} STOIC violates element conservation: {imbalanced}"
            )
    return errors


def _emit_reaction_set(rset: ReactionSetSpec) -> tuple[list[str], list[dict[str, Any]]]:
    lines = [f"REACTIONS {rset.id} {rset.kind}"]
    patches: list[dict[str, Any]] = []
    for rxn in rset.reactions:
        lines.append(f"    REAC-DATA {rxn.rxn_no}")
        rc_parts = []
        if rxn.pre_exp is not None:
            rc_parts.append(f"PRE-EXP={_fmt_num(rxn.pre_exp)}")
        if rxn.act_energy is not None:
            if rxn.act_energy_unit:
                ea_u = rxn.act_energy_unit.strip().strip("<>").strip()
                rc_parts.append(f"ACT-ENERGY={_fmt_num(rxn.act_energy)} <{ea_u}>")
            else:
                rc_parts.append(f"ACT-ENERGY={_fmt_num(rxn.act_energy)}")
        if rxn.t_ref is not None:
            if rxn.t_ref_unit:
                t_u = rxn.t_ref_unit.strip().strip("<>").strip()
                rc_parts.append(f"T-REF={_fmt_num(rxn.t_ref)} <{t_u}>")
            else:
                rc_parts.append(f"T-REF={_fmt_num(rxn.t_ref)}")
        if rc_parts:
            lines.append(f"    RATE-CON {rxn.rxn_no} " + " ".join(rc_parts))
        stoich_str = " / ".join(f"{c.upper()} {_fmt_num(v)}" for c, v in rxn.stoich.items())
        lines.append(f"    STOIC {rxn.rxn_no} {rxn.substream.upper()} {stoich_str}")
        if rxn.exponents:
            exp_str = " / ".join(f"{c.upper()} {_fmt_num(v)}" for c, v in rxn.exponents.items())
            lines.append(f"    POWLAW-EXP {rxn.rxn_no} {rxn.substream.upper()} {exp_str}")
        if rxn.cbasis:
            patches.append(
                {
                    "kind": "reaction_cbasis",
                    "reaction_set": rset.id,
                    "rxn_no": rxn.rxn_no,
                    "basis": rxn.cbasis.upper().replace("-", ""),
                }
            )
    for raw in rset.raw_sentences:
        lines.append(raw if raw.startswith(" ") else f"    {raw}")
    return lines, patches


class FlowsheetCompiler:
    """Compiles a Pydantic FlowsheetIR into verified .inp text + COM patch plan + Step 5.5 preflight."""

    def __init__(
        self,
        config: AspenAutoConfig | None = None,
        preflight: PreflightService | None = None,
    ) -> None:
        self.config = config or get_config()
        self.preflight = preflight or PreflightService(self.config)

    def compile(
        self,
        ir: FlowsheetIR | dict[str, Any],
        *,
        run_preflight: bool = True,
        write_inp_to: str | Path | None = None,
    ) -> dict[str, Any]:
        model = ir if isinstance(ir, FlowsheetIR) else FlowsheetIR.model_validate(ir)

        # Build chemical formula map for pre-emit reaction stoichiometry check
        formula_map = {c.id: (c.formula or c.databank_name) for c in model.components}
        stoich_errors: list[str] = []
        for rset in model.reactions:
            stoich_errors.extend(_check_reaction_atom_balance(rset, formula_map))
        if stoich_errors:
            raise ValueError("Stoichiometry validation failed:\n" + "\n".join(stoich_errors))

        blocks_text: list[str] = []
        com_patches: list[dict[str, Any]] = list(model.com_patches)

        # 1. Header
        hdr: list[str] = [f"; {model.meta.title}"]
        if model.meta.dynamics_results_on:
            hdr.append("DYNAMICS RESULTS=ON")
        u_parts = [f"IN-UNITS {model.meta.units}"]
        if model.meta.pressure_unit:
            u_parts.append(f"PRESSURE={model.meta.pressure_unit}")
        if model.meta.temperature_unit:
            u_parts.append(f"TEMPERATURE={model.meta.temperature_unit}")
        hdr.append(" ".join(u_parts))
        hdr.append(f"DEF-STREAMS {model.meta.stream_class} ALL")

        raw_dbs = model.property_method.databanks or [self.config.default_databank]
        dbs = " / ".join(f"'{d}'" for d in raw_dbs)
        if model.property_method.noaspenpcd:
            dbs += " / NOASPENPCD"
        hdr.append(f"DATABANKS {dbs}")
        psrc = model.property_method.prop_sources or raw_dbs
        hdr.append("PROP-SOURCES " + " / ".join(f"'{d}'" for d in psrc))
        blocks_text.append("\n\n".join(hdr))

        # 2. Components
        comp_lines = ["COMPONENTS"]
        for c in model.components:
            if c.comp_type == "CONVENTIONAL":
                comp_lines.append(f"    {c.id} {c.databank_name}")
            else:
                comp_lines.append(f"    {c.id} {c.databank_name} {c.comp_type}")
        blocks_text.append("\n".join(comp_lines))

        # 3. Properties (+ optional Henry / User PROP-DATA / KOP & Pitzer COM patches)
        prop_lines = [f"PROPERTIES {model.property_method.option_set}"]
        if model.property_method.chemistry_id:
            prop_lines.append(f"    PROPERTIES {model.property_method.option_set} &")
            prop_lines.append(
                f"        CHEMISTRY={model.property_method.chemistry_id} "
                f"TRUE-COMPS={'YES' if model.property_method.true_comps else 'NO'}"
            )
            prop_lines = prop_lines[1:]
        if model.property_method.henry_comps:
            prop_lines.append("    HENRY-COMPS GLOBAL " + " / ".join(c.upper() for c in model.property_method.henry_comps))
        blocks_text.append("\n".join(prop_lines))

        for up in model.property_method.user_prop_data:
            ulines = [f"PROP-DATA {up.dataset_id.upper()}"]
            if up.units:
                ulines.append(f"    IN-UNITS {up.units}")
            ulines.append("    PROP-LIST " + " / ".join(up.prop_list))
            for cid, val in up.pvals.items():
                ulines.append(f"    PVAL {cid.upper()} {_fmt_num(val)}")
            blocks_text.append("\n".join(ulines))

        for slot, val in model.property_method.kop_overrides.items():
            com_patches.append(
                {"kind": "kop", "opset": model.property_method.option_set, "slot": int(slot), "value": int(val)}
            )
        for pt in model.property_method.pitzer_gmptps:
            com_patches.append({"kind": "pitzer_gmptps", **pt})

        # 4. Flowsheet topology edge table
        if model.blocks:
            fs_lines = ["FLOWSHEET"]
            for blk in model.blocks:
                in_str = " ".join(_norm_port(i).stream for i in blk.inlets)
                out_str = " ".join(_norm_port(o).stream for o in blk.outlets)
                row = f"    BLOCK {blk.id}"
                if in_str:
                    row += f" IN={in_str}"
                if out_str:
                    row += f" OUT={out_str}"
                fs_lines.append(row)
            blocks_text.append("\n".join(fs_lines))

        # 5. Streams
        for st in model.streams:
            blocks_text.append("\n".join(_emit_stream(st)))

        # 6. Blocks
        for blk in model.blocks:
            blines, bpatches = _emit_block(blk)
            blocks_text.append("\n".join(blines))
            com_patches.extend(bpatches)

        # 7. Analysis & control objects (before REACTIONS!)
        for ana in model.analysis:
            blocks_text.append("\n".join(emit_analysis_section(ana)))

        # 8. Reactions (ALWAYS LAST before ';')
        for rset in model.reactions:
            rlines, rpatches = _emit_reaction_set(rset)
            blocks_text.append("\n".join(rlines))
            com_patches.extend(rpatches)

        raw_inp = "\n\n".join(blocks_text) + "\n\n;\n"

        # 9. Optional integrated Step 5.5 preflight + auto BIP/PPVAL injection
        preflight_report: dict[str, Any] | None = None
        final_inp = raw_inp
        auto_patched = False
        if run_preflight:
            pf = self.preflight.audit_inp_text(
                raw_inp,
                modules="auto",
                emit_patch=model.property_method.auto_patch_bips,
            )
            preflight_report = pf
            if model.property_method.auto_patch_bips and pf.get("patched_inp_text"):
                final_inp = pf["patched_inp_text"]
                auto_patched = True
                # Re-audit the patched text so caller sees post-patch cleanliness
                pf_after = self.preflight.audit_inp_text(final_inp, modules="auto", emit_patch=False)
                preflight_report["after_auto_patch"] = {
                    "overall_status": pf_after["overall_status"],
                    "exit_code": pf_after["exit_code"],
                    "severity_counts": pf_after["severity_counts"],
                    "finding_count": pf_after["finding_count"],
                }

        written_path: str | None = None
        if write_inp_to is not None:
            dest = self.config.validate_write_path(write_inp_to)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(final_inp, encoding="utf-8")
            written_path = str(dest)

        return {
            "compiled": True,
            "inp_text": final_inp,
            "written_path": written_path,
            "auto_patched_bips": auto_patched,
            "com_patch_plan": com_patches,
            "preflight": preflight_report,
        }


def compile_flowsheet_ir(
    ir: FlowsheetIR | dict[str, Any],
    *,
    run_preflight: bool = True,
    write_inp_to: str | Path | None = None,
    config: AspenAutoConfig | None = None,
) -> dict[str, Any]:
    return FlowsheetCompiler(config=config).compile(
        ir,
        run_preflight=run_preflight,
        write_inp_to=write_inp_to,
    )
