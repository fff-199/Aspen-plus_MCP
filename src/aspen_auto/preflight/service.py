"""Full Clean-Room Step 5.5 5-domain preflight guardrail (syntax + prop + elec + reactor + solids)."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import re
import tempfile
import time
from typing import Any

from ..bridge import OptionalKBBridge
from ..config import AspenAutoConfig, get_config
from ..diagnostics.balances import parse_chemical_formula
from ..models import Finding, PreflightSummary, Severity

TOP_KEYWORDS = {
    "TITLE", "DESCRIPTION", "IN-UNITS", "OUT-UNITS", "DEF-STREAMS", "DATABANKS",
    "PROP-SOURCES", "COMPONENTS", "CISOLID", "CISOLID-COMPS", "NC-COMPS", "FLOWSHEET",
    "PROPERTIES", "PROP-SET", "PROP-DATA", "PROP-TABLE", "PROP-REPLACE", "ESTIMATE",
    "HENRY-COMPS", "CHEMISTRY", "REACTIONS", "STREAM", "BLOCK", "EO-CONV-OPTIONS",
    "EO-CONV-OPTI", "DESIGN-SPEC", "OPTIMIZATION", "SENSITIVITY", "CALCULATOR",
    "CONVERGENCE", "TEAR", "SEQUENCE", "STREAM-REPOR", "REPORT", "HISTORY",
    "RUN-CONTROL", "SIM-OPTIONS", "SYS-OPTIONS", "DYNAMICS", "DISABLE", "END",
}

# Canonical unit-to-SI multipliers: value_SI = value * mult + offset
_UNIT_TO_SI: dict[str, dict[str, tuple[float, float]]] = {
    "temp": {
        "k": (1.0, 0.0), "c": (1.0, 273.15), "degc": (1.0, 273.15),
        "f": (5.0 / 9.0, 459.67 * 5.0 / 9.0), "r": (5.0 / 9.0, 0.0),
    },
    "pres": {
        "pa": (1.0, 0.0), "n/sqm": (1.0, 0.0), "kpa": (1e3, 0.0), "mpa": (1e6, 0.0),
        "bar": (1e5, 0.0), "bara": (1e5, 0.0), "atm": (101325.0, 0.0),
        "psi": (6894.7573, 0.0), "psia": (6894.7573, 0.0), "mmhg": (133.3224, 0.0),
    },
    "ea": {  # J/kmol
        "j/kmol": (1.0, 0.0), "kj/kmol": (1e3, 0.0), "mj/kmol": (1e6, 0.0),
        "j/mol": (1e3, 0.0), "kj/mol": (1e6, 0.0),
        "cal/mol": (4184.0, 0.0), "cal/gmole": (4184.0, 0.0),
        "kcal/mol": (4.184e6, 0.0), "kcal/gmole": (4.184e6, 0.0), "kcal/kmol": (4184.0, 0.0),
        "btu/lbmol": (2326.0, 0.0),
    },
    "length": {
        "m": (1.0, 0.0), "cm": (1e-2, 0.0), "mm": (1e-3, 0.0), "um": (1e-6, 0.0),
        "micron": (1e-6, 0.0), "ft": (0.3048, 0.0), "in": (0.0254, 0.0),
    },
}

_LIGHT_GASES = {"H2", "HYDROGEN", "N2", "NITROGEN", "O2", "OXYGEN", "CO", "CH4", "METHANE", "HE", "AR"}
_CARBOXYLIC_ACIDS = {"ACETIC-ACID", "FORMIC-ACID", "PROPIONIC-ACID", "HAC", "HCOOH"}
_R_GAS_J_KMOL_K = 8314.4626


def parse_value_to_si(token: str, dim: str, default_unit: str) -> float | None:
    """Parse Aspen numeric value with optional inline `<unit>` tag into SI."""
    m = re.match(r"^\s*([+-]?\d*\.?\d+(?:[EeDd][+-]?\d+)?)\s*(?:<([^>]+)>)?", token.strip())
    if not m:
        return None
    val = float(m.group(1).replace("D", "E").replace("d", "e"))
    u = (m.group(2) or default_unit).strip().lower()
    mult, off = _UNIT_TO_SI.get(dim, {}).get(u, (1.0, 0.0))
    return val * mult + off


def insert_inp_patch(inp_text: str, patch_text: str) -> str:
    """Safely insert a PROP-DATA / ESTIMATE patch BEFORE any REACTIONS block (or trailing ';')."""
    patch_clean = patch_text.strip()
    if not patch_clean:
        return inp_text
    lines = inp_text.splitlines()
    insert_idx: int | None = None
    for idx, ln in enumerate(lines):
        if not ln[:1].isspace() and re.match(r"^REACTIONS\b", ln.strip(), re.I):
            insert_idx = idx
            break
    if insert_idx is None:
        for idx in range(len(lines) - 1, -1, -1):
            st = lines[idx].strip()
            if not st:
                continue
            if st == ";":
                insert_idx = idx
            break
    block = ["", "; === AUTO-INJECTED BY ASPEN-AUTO PREFLIGHT ===", patch_clean, ""]
    if insert_idx is None:
        return "\n".join(lines + block) + "\n"
    return "\n".join(lines[:insert_idx] + block + lines[insert_idx:]) + "\n"


def _merge_logical_lines(raw_text: str) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    buf = ""
    start_ln = 1
    for idx, raw in enumerate(raw_text.splitlines(), 1):
        s = raw.rstrip("\r\n")
        if not buf:
            start_ln = idx
        if s.rstrip().endswith("&"):
            buf += s.rstrip()[:-1].rstrip() + " "
        else:
            out.append((start_ln, buf + s))
            buf = ""
    if buf:
        out.append((start_ln, buf))
    return out


def _is_bkp_text(raw_text: str, path: Path | None = None) -> bool:
    if path is not None and path.suffix.lower() == ".bkp":
        return True
    head = raw_text[:4000]
    return ("? " in head and "PFD" in head) or ("ASPEN PLUS" in head and "BACKUP" in head.upper())


def _extract_sections(logical: list[tuple[int, str]]) -> list[tuple[str, str, int, list[tuple[int, str]]]]:
    """Return list of (keyword, header_line, start_line, [(ln_no, line), ...])."""
    secs: list[tuple[str, str, int, list[tuple[int, str]]]] = []
    cur: tuple[str, str, int, list[tuple[int, str]]] | None = None
    for ln_no, ln in logical:
        st = ln.strip()
        if not st or st.startswith(";"):
            continue
        first = st.split()[0].upper()
        if not ln[:1].isspace() and first in TOP_KEYWORDS:
            cur = (first, st, ln_no, [(ln_no, ln)])
            secs.append(cur)
        elif cur is not None:
            cur[3].append((ln_no, ln))
    return secs


def _audit_standalone(raw_text: str, *, is_bkp: bool, modules: list[str], phases: str) -> tuple[list[Finding], str]:
    findings: list[Finding] = []
    patch_parts: list[str] = []
    logical = _merge_logical_lines(raw_text)
    sections = _extract_sections(logical)

    # Global unit defaults from IN-UNITS
    in_units_m = re.search(r"^IN-UNITS\s+([A-Z0-9-]+)(.*)$", raw_text, re.I | re.M)
    unit_sys = in_units_m.group(1).upper() if in_units_m else "ENG"
    unit_rest = (in_units_m.group(2) if in_units_m else "").upper()
    def_t_unit = "c" if unit_sys in ("MET", "METCBAR") else ("k" if unit_sys == "SI" else "f")
    def_p_unit = "bar" if unit_sys in ("MET", "METCBAR") else ("pa" if unit_sys == "SI" else "psi")
    def_ea_unit = "kcal/mol" if unit_sys in ("MET", "METCBAR") else ("j/kmol" if unit_sys == "SI" else "btu/lbmol")
    if "TEMPERATURE=K" in unit_rest:
        def_t_unit = "k"
    elif "TEMPERATURE=C" in unit_rest:
        def_t_unit = "c"
    if "PRESSURE=ATM" in unit_rest:
        def_p_unit = "atm"
    elif "PRESSURE=BAR" in unit_rest:
        def_p_unit = "bar"

    op_m = re.search(r"^\s*PROPERTIES\s+([A-Z0-9-]+)", raw_text, re.I | re.M)
    opset = op_m.group(1).upper() if op_m else ""
    has_noaspenpcd = bool(re.search(r"\bNOASPENPCD\b", raw_text, re.I))
    has_bpval = bool(re.search(r"^\s*BPVAL\b", raw_text, re.I | re.M))
    has_ppval = bool(re.search(r"^\s*PPVAL\b", raw_text, re.I | re.M))
    has_unifac_est = bool(re.search(r"\b(NRTL|UNIQ|WILSON|UNIQUAC)\b.*\bUNIFAC\b", raw_text, re.I))
    stream_cls_m = re.search(r"^DEF-STREAMS\s+([A-Z0-9-]+)", raw_text, re.I | re.M)
    stream_class = stream_cls_m.group(1).upper() if stream_cls_m else "CONVEN"

    # Parse components (CID -> databank_name)
    comp_map: dict[str, str] = {}
    for kw, _, _, body in sections:
        if kw != "COMPONENTS":
            continue
        for idx, (_, ln) in enumerate(body):
            txt = ln.strip()[len("COMPONENTS") :].strip() if idx == 0 else ln.strip()
            for chunk in txt.split("/"):
                toks = chunk.strip().split()
                if toks:
                    comp_map[toks[0].upper()] = (toks[1].upper() if len(toks) > 1 else toks[0].upper())
    cids = list(comp_map.keys())
    all_comp_tokens = set(cids) | set(comp_map.values())

    # Estimate typical operating temperature (K) and max pressure (bar) from streams/blocks
    temps_k: list[float] = []
    pres_bar_list: list[float] = []
    for m_t in re.finditer(r"\bTEMP\s*=\s*([+-]?\d*\.?\d+(?:[EeDd][+-]?\d+)?(?:\s*<[^>]+>)?)", raw_text, re.I):
        tv = parse_value_to_si(m_t.group(1), "temp", def_t_unit)
        if tv is not None and 50.0 < tv < 3000.0:
            temps_k.append(tv)
    for m_p in re.finditer(r"\bPRES\s*=\s*([+-]?\d*\.?\d+(?:[EeDd][+-]?\d+)?(?:\s*<[^>]+>)?)", raw_text, re.I):
        pv = parse_value_to_si(m_p.group(1), "pres", def_p_unit)
        if pv is not None and pv > 0:
            pres_bar_list.append(pv / 1e5)
    t_typical_k = sum(temps_k) / len(temps_k) if temps_k else 350.0
    p_max_bar = max(pres_bar_list) if pres_bar_list else 1.013

    # ==================================================================
    # 1) SYNTAX & DEAD-END GUARD (.inp)
    # ==================================================================
    if "syntax" in modules and not is_bkp:
        if re.search(r"^PROP-TABLE\s+(PURE-[A-Z0-9_-]*|GENERIC)\b", raw_text, re.I | re.M):
            findings.append(Finding(
                module="syntax", axis="INP_SYNTAX_GUARD", severity=Severity.CRITICAL,
                code="INP_EXPORT4_PROP_TABLE_BLOCKER", target="PROP-TABLE",
                message="Export(4) `PROP-TABLE PURE-*` / `GENERIC` silently blocks `Run2()` from launching the engine.",
                fix="Strip `PROP-TABLE PURE-*` sections before `InitFromFile2`.",
            ))

        bad_ids = re.findall(r"^(?:BLOCK|STREAM|SENSITIVITY|DESIGN-SPEC|OPTIMIZATION|CALCULATOR)\s+([A-Z0-9-]*_[A-Z0-9_-]*)", raw_text, re.I | re.M)
        if bad_ids:
            findings.append(Finding(
                module="syntax", axis="INP_SYNTAX_GUARD", severity=Severity.CRITICAL,
                code="INP_ID_CONTAINS_UNDERSCORE", target=", ".join(bad_ids[:6]),
                message=f"Aspen ID(s) contain underscore '_': {', '.join(bad_ids[:6])}.",
                fix="Replace underscores '_' with hyphens '-'.",
            ))

        too_long = [c for c in cids if len(c) > 9]
        trunc_9 = [c for c in cids if len(c) == 9]
        if too_long:
            findings.append(Finding(
                module="syntax", axis="INP_SYNTAX_GUARD", severity=Severity.CRITICAL,
                code="INP_COMP_ID_EXCEEDS_9_CHARS", target=", ".join(too_long[:6]),
                message=f"Component ID(s) exceed Aspen's 9-char maximum: {', '.join(too_long[:6])}.",
                fix="Shorten component IDs to <= 8 characters.",
            ))
        elif trunc_9:
            findings.append(Finding(
                module="syntax", axis="INP_SYNTAX_GUARD", severity=Severity.INFO,
                code="INP_COMP_ID_9_CHAR_TRUNCATION", target=", ".join(trunc_9[:6]),
                message=f"9-char component ID(s) ({', '.join(trunc_9[:6])}) are truncated to 8 chars in Aspen reports/tree.",
                fix="Prefer <= 8-char IDs.",
            ))

        # CALCULATOR Fortran col-7 alignment
        in_calc = False
        bad_f: list[int] = []
        for idx, raw_ln in enumerate(raw_text.splitlines(), 1):
            st = raw_ln.strip()
            if not st or st.startswith(";"):
                continue
            first = st.split()[0].upper()
            if not raw_ln[:1].isspace() and first in TOP_KEYWORDS:
                in_calc = first == "CALCULATOR"
                continue
            if in_calc and raw_ln.startswith("F") and len(raw_ln) > 1 and raw_ln[1] in (" ", "\t"):
                body = raw_ln[1:]
                stripped = body.lstrip(" ")
                lead = len(body) - len(stripped)
                if stripped and stripped[0] not in ("C", "c", "*", "!") and lead < 5 and not re.match(r"^\s*\d+\s+", body):
                    bad_f.append(idx)
        if bad_f:
            findings.append(Finding(
                module="syntax", axis="INP_SYNTAX_GUARD", severity=Severity.WARN,
                code="INP_CALCULATOR_FORTRAN_COL7", target=f"lines:{bad_f[:5]}",
                message=f"CALCULATOR Fortran 'F' line(s) {bad_f[:5]} start before column 7.",
                fix="Indent statements to column 7 (`F      stmt`, 5 spaces after 'F').",
            ))

        if re.search(r"\bESTIMATE\s+ALL\b", raw_text, re.I) and not has_unifac_est and not has_bpval:
            findings.append(Finding(
                module="syntax", axis="INP_SYNTAX_GUARD", severity=Severity.WARN,
                code="INP_ESTIMATE_ALL_NO_EXPLICIT_BIP", target="ESTIMATE",
                message="`ESTIMATE ALL` does not automatically estimate missing NRTL/UNIQUAC binary pairs via UNIFAC.",
                fix="Add explicit `NRTL <c1> <c2> UNIFAC` lines or remove `/ NOASPENPCD`.",
            ))

        if unit_sys == "ENG" and in_units_m is not None:
            findings.append(Finding(
                module="syntax", axis="INP_SYNTAX_GUARD", severity=Severity.WARN,
                code="INP_ENG_UNITS_TRAP", target="IN-UNITS",
                message="`IN-UNITS ENG` interprets bare temperatures in degF and pressures in psia.",
                fix="Switch to `IN-UNITS MET` or `IN-UNITS SI`.",
            ))

        if re.search(r"^CASE-STUDY\b", raw_text, re.I | re.M):
            findings.append(Finding(
                module="syntax", axis="DEAD_END_GUARD", severity=Severity.CRITICAL,
                code="DEAD_END_CASE_STUDY", target="CASE-STUDY",
                message="CASE-STUDY is a dead contract (parsed silently, never executed by Aspen Plus).",
                fix="Replace with multi-VARY `SENSITIVITY` grid.",
            ))

        if re.search(r"REBOILER\s*=\s*KETTLE", raw_text, re.I):
            findings.append(Finding(
                module="syntax", axis="DEAD_END_GUARD", severity=Severity.CRITICAL,
                code="DEAD_END_REBOILER_KETTLE", target="RADFRAC",
                message="Explicit `REBOILER=KETTLE` triggers parser/DOF issues in .inp decks.",
                fix="Omit `REBOILER` for standard kettle default, or use `REBOILER=NONE`.",
            ))

        seen_rxn = False
        after_rxn: list[str] = []
        for kw, _, ln_no, _ in sections:
            if kw == "REACTIONS":
                seen_rxn = True
            elif seen_rxn and kw in ("BLOCK", "STREAM", "FLOWSHEET", "PROP-DATA", "PROPERTIES"):
                after_rxn.append(f"{kw}@L{ln_no}")
        if after_rxn:
            findings.append(Finding(
                module="syntax", axis="INP_SYNTAX_GUARD", severity=Severity.WARN,
                code="INP_REACTIONS_NOT_LAST", target=", ".join(after_rxn[:4]),
                message=f"Section(s) appear after REACTIONS ({', '.join(after_rxn[:4])}); REACTIONS must be last.",
                fix="Move REACTIONS paragraphs to the end of the .inp file before ';'.",
            ))

    # ==================================================================
    # 2) PROPERTY & BIP 5-AXIS GUARD
    # ==================================================================
    if "prop" in modules:
        is_gamma = any(k in opset for k in ("NRTL", "UNIQ", "WILSON", "VANLAAR", "MARGULES")) and "ELEC" not in opset and "ENRTL" not in opset
        if is_gamma and has_noaspenpcd and not has_bpval and not has_unifac_est and len(cids) >= 2:
            findings.append(Finding(
                module="prop", axis="BIP_SILENT_IDEAL", severity=Severity.CRITICAL,
                code="NOASPENPCD_MISSING_GAMMA_BIPS", target=opset,
                message=(
                    f"`{opset}` with `/ NOASPENPCD` and no explicit `BPVAL` silently zeroes binary parameters "
                    "(gamma = 1, azeotropes vanish) with PER_ERROR = 0."
                ),
                fix="Remove `/ NOASPENPCD` so Aspen loads its licensed databanks, inject explicit `BPVAL`s, or add `ESTIMATE ... UNIFAC`.",
            ))
            if len(cids) <= 6 and not any(re.search(r"[+-]\d*$", c) for c in cids):
                pname = "UNIQ" if "UNIQ" in opset else "NRTL"
                patch_parts.append(
                    "ESTIMATE\n"
                    + "\n".join(f"    {pname} {cids[i]} {cids[j]} UNIFAC" for i in range(len(cids)) for j in range(i + 1, len(cids)))
                )

        is_lle = phases.upper() in ("LLE", "VLLE") or bool(re.search(r"\b(DECANTER|EXTRACT|L2-COMPS|L2-STAGES)\b", raw_text, re.I))
        if "WILSON" in opset and is_lle:
            findings.append(Finding(
                module="prop", axis="PHASE_MODEL", severity=Severity.CRITICAL,
                code="WILSON_CANNOT_MODEL_LLE", target=opset,
                message="WILSON activity model cannot mathematically predict liquid-liquid phase splitting (LLE/VLLE).",
                fix="Switch OptionSet to NRTL or UNIQUAC.",
            ))

        if (all_comp_tokens & _CARBOXYLIC_ACIDS) and opset and "HOC" not in opset:
            findings.append(Finding(
                module="prop", axis="VAPOR_DIMERIZATION", severity=Severity.WARN,
                code="CARBOXYLIC_ACID_WITHOUT_HOC", target=opset,
                message="Associating carboxylic acid detected without Hayden-O'Connell (`-HOC`) vapor model.",
                fix="Consider switching to `NRTL-HOC` or `UNIQ-HOC` to capture vapor-phase dimerization.",
            ))

        if is_gamma and p_max_bar >= 15.0 and not any(k in opset for k in ("-RK", "-HOC", "-NTH")):
            findings.append(Finding(
                module="prop", axis="HIGH_PRESSURE_VAPOR", severity=Severity.WARN,
                code="LOW_P_GAMMA_METHOD_AT_HIGH_PRESSURE", target=f"{opset}@{p_max_bar:.1f}bar",
                message=f"Ideal-gas vapor phase (`{opset}`) used at elevated pressure ({p_max_bar:.1f} bar).",
                fix="Use `NRTL-RK` / `UNIQ-RK` (up to ~15 bar) or a cubic EOS (`PENG-ROB` / `RK-SOAVE` / `PSRK`) above 15 bar.",
            ))

        light_present = sorted(all_comp_tokens & _LIGHT_GASES)
        if is_gamma and light_present and not re.search(r"\bHENRY-COMPS\b", raw_text, re.I) and len(cids) >= 2:
            findings.append(Finding(
                module="prop", axis="SUPERCRITICAL_HENRY", severity=Severity.WARN,
                code="SUPERCRITICAL_GAS_WITHOUT_HENRY_COMPS", target=", ".join(light_present[:4]),
                message=f"Light/supercritical gas(es) ({', '.join(light_present[:4])}) under activity-coefficient model `{opset}` without `HENRY-COMPS`.",
                fix="Declare supercritical solutes in `HENRY-COMPS` or switch to an EOS method (`PENG-ROB` / `RK-SOAVE`).",
            ))

    # ==================================================================
    # 3) ELECTROLYTE & CHEMISTRY 6-AXIS GUARD
    # ==================================================================
    if "elec" in modules:
        has_ions = any(re.search(r"[+-]\d*$", c) for c in cids)
        is_elec_op = any(k in opset for k in ("ELEC", "ENRTL", "PITZER", "OLI"))
        has_chemistry = bool(re.search(r"(?:^|\s)CHEMISTRY\b", raw_text, re.I))
        has_true_comps = bool(re.search(r"TRUE-COMPS\s*=\s*YES", raw_text, re.I))

        if has_ions and opset and not is_elec_op:
            findings.append(Finding(
                module="elec", axis="E1_OPSET", severity=Severity.WARN,
                code="IONS_IN_NON_ELECTROLYTE_OPSET", target=opset,
                message=f"Ionic species detected under non-electrolyte method `{opset}` (ion activity/pH/salting-out unreliable).",
                fix="Switch to `ELECNRTL` + `CHEMISTRY` + `TRUE-COMPS=YES`.",
            ))
        if opset == "ENRTL-RK" and not re.search(r"\b(ACIDGAS|GMENCC)\b", raw_text, re.I):
            findings.append(Finding(
                module="elec", axis="E2_ENRTL_RK_COLLAPSE", severity=Severity.CRITICAL,
                code="ENRTL_RK_MISSING_GMENCC", target="ENRTL-RK",
                message="`ENRTL-RK` without `ACIDGAS` databank or explicit `GMENCC` silently collapses to PDH-only (salting-out vanishes).",
                fix="Use `ELECNRTL` for general aqueous salts, or attach `'APESV140 ACIDGAS'` / explicit `GMENCC` `PPVAL`.",
            ))
        if is_elec_op and has_chemistry and not has_true_comps:
            findings.append(Finding(
                module="elec", axis="E3_TRUE_COMPS", severity=Severity.WARN,
                code="ELECTROLYTE_TRUE_COMPS_NOT_ENABLED", target=opset,
                message="Electrolyte `CHEMISTRY` present without explicit `TRUE-COMPS=YES` (apparent-component reporting can mask speciation/pH).",
                fix="Set `TRUE-COMPS=YES` in `PROPERTIES` to track true ionic speciation explicitly.",
            ))
        if is_elec_op and has_ions and not has_chemistry and "PITZER" not in opset:
            findings.append(Finding(
                module="elec", axis="E4_MISSING_CHEMISTRY", target=opset, severity=Severity.INFO,
                code="IONS_WITHOUT_CHEMISTRY_BLOCK",
                message="Ionic species present without a `CHEMISTRY` block (strong complete dissociation assumed; no pH/weak-acid equilibria).",
                fix="Add a `CHEMISTRY` paragraph if weak electrolytes, hydrolysis, or salt precipitation equilibria are needed.",
            ))
        # K-STOIC molality vs mole-fraction basis shift (~1.75 pH error!)
        if re.search(r"\bK-STOIC\b", raw_text, re.I) and not re.search(r"BASIS\s*=\s*(MOLALITY|MOLE-FRAC|MOLARITY)", raw_text, re.I):
            findings.append(Finding(
                module="elec", axis="E5_KSTOIC_BASIS", severity=Severity.WARN,
                code="KSTOIC_IMPLICIT_CONCENTRATION_BASIS", target="K-STOIC",
                message="`K-STOIC` lacks an explicit concentration basis; confusing molality vs mole-fraction shifts pK by ln(55.51) (~1.75 pH units!).",
                fix="Verify `K-STOIC` constants match Aspen's active equilibrium basis (mole-fraction vs molality).",
            ))
        if re.search(r"\bGMPTPS\b", raw_text, re.I) and (has_bpval or has_ppval):
            findings.append(Finding(
                module="elec", axis="E6_PITZER_TERNARY", severity=Severity.CRITICAL,
                code="PITZER_GMPTPS_INP_TRAP", target="GMPTPS",
                message="Writing Pitzer ternary `GMPTPS` via `.inp` `BPVAL`/`PPVAL` fails parsing or silently drops 3rd ion `CID2B`.",
                fix="Inject `GMPTPS` via COM `Elements.InsertRow(0, 0)` after loading (`com_patches`).",
            ))

    # ==================================================================
    # 4) REACTOR & KINETICS 6-AXIS GUARD
    # ==================================================================
    if "reactor" in modules:
        formula_map = {cid: dbn for cid, dbn in comp_map.items()}
        for kw, hdr, ln_no, body in sections:
            sec_txt = "\n".join(ln for _, ln in body)

            # R1: STOIC element conservation check
            for b_ln_no, ln in body:
                m_st = re.match(r"^\s*STOIC\s+(\d+)\s+[A-Z0-9-]+\s+(.+)$", ln, re.I)
                if not m_st:
                    continue
                rno, st_body = m_st.group(1), m_st.group(2)
                el_sum: dict[str, float] = {}
                all_parsed = True
                for part in st_body.split("/"):
                    toks = part.strip().split()
                    if len(toks) >= 2:
                        try:
                            coef = float(toks[1])
                        except ValueError:
                            continue
                        parsed = parse_chemical_formula(toks[0], formula_map=formula_map)
                        if parsed is None:
                            all_parsed = False
                            break
                        for el, cnt in parsed.items():
                            el_sum[el] = el_sum.get(el, 0.0) + coef * cnt
                if all_parsed and el_sum:
                    imbal = {k: round(v, 5) for k, v in el_sum.items() if abs(v) > 1e-3}
                    if imbal:
                        findings.append(Finding(
                            module="reactor", axis="R1_STOIC_BALANCE", severity=Severity.CRITICAL,
                            code="REACTOR_STOIC_ATOM_IMBALANCE", target=f"STOIC#{rno}@L{b_ln_no}",
                            message=f"Reaction STOIC #{rno} at line {b_ln_no} violates element conservation: {imbal}.",
                            fix="Balance stoichiometric coefficients before importing (Aspen rejects unbalanced STOIC with COM 2041).",
                        ))

            # R2: Activation energy Ea/(R*T) exponential underflow check (exp(-80.59) -> 0!)
            if kw == "REACTIONS":
                for b_ln_no, ln in body:
                    m_ea = re.search(r"\bACT-ENERGY\s*=\s*([+-]?\d*\.?\d+(?:[EeDd][+-]?\d+)?(?:\s*<[^>]+>)?)", ln, re.I)
                    if m_ea:
                        ea_j_kmol = parse_value_to_si(m_ea.group(1), "ea", def_ea_unit)
                        if ea_j_kmol is not None:
                            ratio = ea_j_kmol / (_R_GAS_J_KMOL_K * max(t_typical_k, 200.0))
                            if ratio > 80.59:
                                findings.append(Finding(
                                    module="reactor", axis="R2_EA_UNDERFLOW", severity=Severity.CRITICAL,
                                    code="REACTOR_EA_EXPONENTIAL_UNDERFLOW", target=f"{hdr}@L{b_ln_no}",
                                    message=(
                                        f"Activation energy Ea/(R*T) = {ratio:.1f} > 80.59 at T~{t_typical_k:.0f} K "
                                        "(exp(-Ea/RT) underflows to ~0; likely J/kmol entered in kcal/mol units!)."
                                    ),
                                    fix="Check `ACT-ENERGY` units (`IN-UNITS MET` uses kcal/mol, `SI` uses J/kmol) or add explicit `<kJ/mol>` tag.",
                                ))
                if re.search(r"REAC-CLASS\s*=\s*LHHW", sec_txt, re.I):
                    findings.append(Finding(
                        module="reactor", axis="R4_LHHW", severity=Severity.INFO,
                        code="LHHW_VERBATIM_RULE", target=hdr,
                        message="LHHW reaction set detected: never perform naive text chemical substitution (Dead-End #9).",
                        fix="Use `aspen_template_prune` (verbatim sentence pruner) + COM value edits.",
                    ))

            # R3/R5/R6: Block-specific reactor checks
            if kw == "BLOCK":
                toks = hdr.split()
                bname = toks[1] if len(toks) > 1 else "?"
                btype = toks[2].upper() if len(toks) > 2 else ""

                if btype == "RCSTR":
                    if re.search(r"\bSPEC-PHASE\b", sec_txt, re.I):
                        findings.append(Finding(
                            module="reactor", axis="R3_PHASE", severity=Severity.WARN,
                            code="RCSTR_INVALID_SPEC_PHASE_KEYWORD", target=bname,
                            message="`SPEC-PHASE` is not a valid `.inp` keyword for RCSTR.",
                            fix=f"Remove `SPEC-PHASE` and apply COM patch `\\Data\\Blocks\\{bname}\\Input\\PHASE = 'L'`.",
                        ))
                    if not re.search(r"\bREACTIONS\b", sec_txt, re.I):
                        findings.append(Finding(
                            module="reactor", axis="R3_UNATTACHED_RXN", severity=Severity.WARN,
                            code="REACTOR_NO_REACTIONS_ATTACHED", target=bname,
                            message=f"RCSTR `{bname}` has no `REACTIONS RXN-IDS=...` attached (runs inert).",
                            fix="Attach `REACTIONS RXN-IDS=<rxn_set>` inside the block.",
                        ))

                if btype == "RPLUG":
                    m_void = re.search(r"\bBED-VOIDAGE\s*=\s*([+-]?\d*\.?\d+)", sec_txt, re.I)
                    if m_void:
                        eps = float(m_void.group(1))
                        if not (0.05 < eps < 0.99):
                            findings.append(Finding(
                                module="reactor", axis="R6_ERGUN_BOUNDS", severity=Severity.CRITICAL,
                                code="RPLUG_INVALID_BED_VOIDAGE", target=bname,
                                message=f"RPlug `{bname}` BED-VOIDAGE={eps} outside physical packed-bed range (0.05, 0.99); Ergun dP diverges.",
                                fix="Set realistic packed-bed voidage (typically 0.35 - 0.55).",
                            ))
                    m_dp = re.search(r"\bDP\s*=\s*([+-]?\d*\.?\d+(?:[EeDd][+-]?\d+)?(?:\s*<[^>]+>)?)", sec_txt, re.I)
                    if m_dp:
                        dp_m = parse_value_to_si(m_dp.group(1), "length", "m")
                        if dp_m is not None and dp_m <= 1e-6:
                            findings.append(Finding(
                                module="reactor", axis="R6_ERGUN_BOUNDS", severity=Severity.CRITICAL,
                                code="RPLUG_NONPHYSICAL_PARTICLE_DIAM", target=bname,
                                message=f"RPlug `{bname}` catalyst diameter DP={dp_m} m is too small for Ergun equation.",
                                fix="Check `DP` units (mm vs m).",
                            ))
                    if not re.search(r"\bREACTIONS\b", sec_txt, re.I):
                        findings.append(Finding(
                            module="reactor", axis="R3_UNATTACHED_RXN", severity=Severity.WARN,
                            code="REACTOR_NO_REACTIONS_ATTACHED", target=bname,
                            message=f"RPlug `{bname}` has no `REACTIONS RXN-IDS=...` attached.",
                            fix="Attach `REACTIONS RXN-IDS=<rxn_set>`.",
                        ))

    # ==================================================================
    # 5) SOLIDS / PSD / NC / MULTIPHASE S1-S6 GUARD
    # ==================================================================
    if "solids" in modules:
        # S1: Stream class vs solids substream usage
        uses_solid_sub = bool(re.search(r"\bSUBSTREAM\s+(CISOLID|CIPSD|NC|NCPSD)\b", raw_text, re.I))
        if uses_solid_sub and stream_class == "CONVEN":
            findings.append(Finding(
                module="solids", axis="S1_STREAM_CLASS", severity=Severity.CRITICAL,
                code="SOLIDS_SUBSTREAM_UNDER_CONVEN_CLASS", target="DEF-STREAMS",
                message="Solids substream (`CISOLID`/`CIPSD`/`NC`/`NCPSD`) declared under `DEF-STREAMS CONVEN`.",
                fix="Change `DEF-STREAMS` to `MIXCISLD`, `MIXCIPSD`, `MIXNCPSD`, or `MCINCPSD`.",
            ))

        # S2: PSD weight fractions must sum to 1.0
        for m_psd in re.finditer(r"^\s*PSD\s+([0-9.eE+\-\s/]+)$", raw_text, re.I | re.M):
            nums = [float(x) for x in re.findall(r"[+-]?\d*\.?\d+(?:[Ee][+-]?\d+)?", m_psd.group(1))]
            if len(nums) >= 2:
                s_val = sum(nums)
                if abs(s_val - 1.0) > 0.02 and abs(s_val - 100.0) > 1.0:
                    findings.append(Finding(
                        module="solids", axis="S2_PSD_SUM", severity=Severity.CRITICAL,
                        code="SOLIDS_PSD_FRACTION_SUM_MISMATCH", target="PSD",
                        message=f"PSD distribution values sum to {s_val:.4f} (expected 1.0).",
                        fix="Normalize PSD interval weight fractions so they sum to 1.0.",
                    ))

        # S3: NC ULTANAL must sum to 100 wt%
        for m_ult in re.finditer(r"\bULTANAL\s+([A-Z0-9\s./+-]+)", raw_text, re.I):
            nums = [float(x) for x in re.findall(r"(?<![A-Za-z0-9_])(\d+(?:\.\d+)?)(?![A-Za-z0-9_])", m_ult.group(1))]
            if len(nums) >= 3:
                s_ult = sum(nums)
                if abs(s_ult - 100.0) > 0.5:
                    findings.append(Finding(
                        module="solids", axis="S3_NC_ULTANAL", severity=Severity.CRITICAL,
                        code="NC_ULTANAL_SUM_NOT_100", target="ULTANAL",
                        message=f"Nonconventional component `ULTANAL` sums to {s_ult:.2f}% (must equal 100 wt%).",
                        fix="Adjust ultimate analysis components (Ash/C/H/N/Cl/S/O) to sum exactly to 100%.",
                    ))

        # S4-S6: Block-level solids checks
        for kw, hdr, _, body in sections:
            if kw != "BLOCK":
                continue
            toks = hdr.split()
            bname = toks[1] if len(toks) > 1 else "?"
            btype = toks[2].upper() if len(toks) > 2 else ""
            sec_txt = "\n".join(ln for _, ln in body)

            if btype == "CRUSHER":
                m_css = re.search(r"\bCSS\s*=\s*([+-]?\d*\.?\d+(?:[Ee][+-]?\d+)?)", sec_txt, re.I)
                m_oss = re.search(r"\bOSS\s*=\s*([+-]?\d*\.?\d+(?:[Ee][+-]?\d+)?)", sec_txt, re.I)
                if m_css and m_oss and float(m_css.group(1)) >= float(m_oss.group(1)):
                    findings.append(Finding(
                        module="solids", axis="S4_CRUSHER_GEOM", severity=Severity.CRITICAL,
                        code="CRUSHER_CSS_GE_OSS", target=bname,
                        message=f"Crusher `{bname}` closed-side setting CSS ({m_css.group(1)}) >= OSS ({m_oss.group(1)}).",
                        fix="Ensure CSS < OSS.",
                    ))

            if btype == "FLUIDBED" and not re.search(r"\bREACTIONS\s+RXN-ID", sec_txt, re.I):
                findings.append(Finding(
                    module="solids", axis="S5_FLUIDBED_RXN", severity=Severity.WARN,
                    code="FLUIDBED_UNATTACHED_REACTIONS", target=bname,
                    message=f"FLUIDBED `{bname}` has no `REACTIONS RXN-ID` attached (runs inert without chemical reaction).",
                    fix="Attach `REACTIONS RXN-ID=<rxn_set>` inside the FLUIDBED block if reactive fluidization is intended.",
                ))

            if btype == "CFUGE":
                m_por = re.search(r"\bPOROSITY\s*=\s*([+-]?\d*\.?\d+)", sec_txt, re.I)
                if m_por:
                    por = float(m_por.group(1))
                    if not (0.24 <= por <= 0.95):
                        findings.append(Finding(
                            module="solids", axis="S6_CFUGE_POROSITY", severity=Severity.CRITICAL,
                            code="CFUGE_POROSITY_OUT_OF_BOUNDS", target=bname,
                            message=f"Centrifuge `{bname}` cake porosity ({por}) outside Aspen valid bounds [0.24, 0.95].",
                            fix="Set cake porosity strictly within [0.24, 0.95].",
                        ))

            if btype == "DRYER":
                m_cm = re.search(r"\bCRIT-MOIST\s*=\s*([+-]?\d*\.?\d+)", sec_txt, re.I)
                m_em = re.search(r"\bEQ-MOIST\s*=\s*([+-]?\d*\.?\d+)", sec_txt, re.I)
                if m_cm and m_em and float(m_cm.group(1)) <= float(m_em.group(1)):
                    findings.append(Finding(
                        module="solids", axis="S6_DRYER_MOISTURE", severity=Severity.CRITICAL,
                        code="DRYER_CRIT_MOIST_LE_EQ_MOIST", target=bname,
                        message=f"Dryer `{bname}` critical moisture ({m_cm.group(1)}) <= equilibrium moisture ({m_em.group(1)}).",
                        fix="Ensure CRIT-MOIST > EQ-MOIST.",
                    ))

    return findings, "\n\n".join(patch_parts)


def _detect_modules(raw_text: str, is_bkp: bool) -> list[str]:
    mods = ([] if is_bkp else ["syntax"]) + ["prop"]
    if re.search(r"\b(ELECNRTL|ENRTL|PITZER|CHEMISTRY|TRUE-COMPS|K-STOIC)\b|[A-Z0-9][+-]\d*\b", raw_text, re.I):
        mods.append("elec")
    if re.search(r"\b(RCSTR|RPLUG|RBATCH|RGIBBS|REQUIL|RSTOIC|RYIELD|REACTIONS)\b", raw_text, re.I):
        mods.append("reactor")
    if re.search(r"\b(CRUSHER|SCREEN|CYCLONE|FLUIDBED|DRYER|CFUGE|CIPSD|NCPSD|CISOLID|ULTANAL|PSD)\b", raw_text, re.I):
        mods.append("solids")
    return mods


class PreflightService:
    """Full standalone Step 5.5 5-domain preflight guardrail with optional external KB plugin."""

    def __init__(
        self,
        config: AspenAutoConfig | None = None,
        bridge: OptionalKBBridge | None = None,
    ) -> None:
        self.config = config or get_config()
        self.bridge = bridge or OptionalKBBridge(self.config)

    def audit_file(
        self,
        file_path: str | Path,
        *,
        modules: str = "auto",
        phases: str = "AUTO",
        emit_patch: bool = True,
        apply_patch_to: str | Path | None = None,
    ) -> PreflightSummary:
        t0 = time.perf_counter()
        target = Path(file_path).resolve()
        if not target.exists():
            raise FileNotFoundError(f"Model file not found: {target}")
        if target.is_dir():
            raise ValueError(f"Expected a .inp or .bkp model file, but received a directory: {target}")

        ext_pf = self.bridge.load_optional_script("aspen_preflight", "aspen_preflight.py")
        if ext_pf is not None:
            try:
                raw = ext_pf.run_preflight(
                    target,
                    modules=modules,
                    phases=phases,
                    emit_patch=emit_patch or (apply_patch_to is not None),
                )
                applied_path: str | None = None
                if apply_patch_to is not None:
                    if raw["format"] != "inp":
                        raise ValueError("apply_patch_to only supports .inp files.")
                    out_p = self.config.validate_write_path(apply_patch_to)
                    orig = target.read_text(encoding="utf-8", errors="ignore")
                    patched = insert_inp_patch(orig, raw.get("patchText", ""))
                    out_p.parent.mkdir(parents=True, exist_ok=True)
                    out_p.write_text(patched, encoding="utf-8")
                    applied_path = str(out_p)
                findings = [
                    Finding(
                        module=f.get("module", "unknown"),
                        axis=f.get("axis", ""),
                        severity=Severity(f.get("severity", "INFO")),
                        code=f.get("code", ""),
                        target=f.get("target", ""),
                        message=f.get("message", ""),
                        fix=f.get("fix", ""),
                    )
                    for f in raw.get("findings", [])
                ]
                return PreflightSummary(
                    file=raw["file"],
                    format=raw["format"],
                    overall_status=Severity(raw["overallStatus"]),
                    exit_code=int(raw["exitCode"]),
                    modules_run=list(raw["modulesRun"]),
                    severity_counts=dict(raw["severityCounts"]),
                    finding_count=int(raw["findingCount"]),
                    findings=findings,
                    patch_text=raw.get("patchText", ""),
                    applied_patch_file=applied_path,
                    module_summaries={"engine": "external_kb_plugin", **dict(raw.get("moduleSummaries", {}))},
                    elapsed_sec=float(raw.get("elapsedSec", 0.0)),
                )
            except Exception:
                pass

        raw_text = target.read_bytes().decode("latin-1", errors="ignore")
        is_bkp = _is_bkp_text(raw_text, target)
        if modules == "auto":
            selected = _detect_modules(raw_text, is_bkp)
        elif modules == "all":
            selected = ([] if is_bkp else ["syntax"]) + ["prop", "elec", "reactor", "solids"]
        else:
            selected = [m.strip().lower() for m in modules.split(",") if m.strip()]

        findings, patch_text = _audit_standalone(raw_text, is_bkp=is_bkp, modules=selected, phases=phases)
        if not emit_patch and apply_patch_to is None:
            patch_text = ""

        applied_path = None
        if apply_patch_to is not None:
            if is_bkp:
                raise ValueError("apply_patch_to only supports .inp files.")
            out_p = self.config.validate_write_path(apply_patch_to)
            patched = insert_inp_patch(target.read_text(encoding="utf-8", errors="ignore"), patch_text)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(patched, encoding="utf-8")
            applied_path = str(out_p)

        sc = Counter(f.severity.value for f in findings)
        if sc["CRITICAL"] > 0:
            overall, rc = Severity.CRITICAL, 2
        elif sc["WARN"] > 0:
            overall, rc = Severity.WARN, 1
        elif sc["INFO"] > 0:
            overall, rc = Severity.INFO, 0
        else:
            overall, rc = Severity.PASS, 0

        return PreflightSummary(
            file=str(target),
            format="bkp" if is_bkp else "inp",
            overall_status=overall,
            exit_code=rc,
            modules_run=selected,
            severity_counts={"CRITICAL": sc["CRITICAL"], "WARN": sc["WARN"], "INFO": sc["INFO"]},
            finding_count=len(findings),
            findings=findings,
            patch_text=patch_text,
            applied_patch_file=applied_path,
            module_summaries={"engine": "standalone_cleanroom_full_5domain"},
            elapsed_sec=round(time.perf_counter() - t0, 3),
        )

    def audit_inp_text(
        self,
        inp_text: str,
        *,
        modules: str = "auto",
        phases: str = "AUTO",
        emit_patch: bool = True,
    ) -> dict[str, Any]:
        stage_root = self.config.ensure_safe_stage_root()
        with tempfile.TemporaryDirectory(prefix="preflight_", dir=str(stage_root)) as td:
            tmp_inp = Path(td) / "draft.inp"
            tmp_inp.write_text(inp_text, encoding="utf-8")
            summary = self.audit_file(tmp_inp, modules=modules, phases=phases, emit_patch=emit_patch)
            patched_text = insert_inp_patch(inp_text, summary.patch_text) if (emit_patch and summary.patch_text) else ""
            out = summary.model_dump(mode="json")
            out["patched_inp_text"] = patched_text
            return out
