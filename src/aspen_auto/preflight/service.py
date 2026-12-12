"""Standalone Clean-Room Step 5.5 preflight guardrail (syntax + prop + elec + reactor + solids) with optional KB plugin."""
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


def _audit_standalone(raw_text: str, *, is_bkp: bool, modules: list[str], phases: str) -> tuple[list[Finding], str]:
    findings: list[Finding] = []
    patch_parts: list[str] = []
    logical = _merge_logical_lines(raw_text)

    # Extract basic metadata for cross-module checks
    op_m = re.search(r"^\s*PROPERTIES\s+([A-Z0-9-]+)", raw_text, re.I | re.M)
    opset = op_m.group(1).upper() if op_m else ""
    has_noaspenpcd = bool(re.search(r"\bNOASPENPCD\b", raw_text, re.I))
    has_bpval = bool(re.search(r"^\s*BPVAL\b", raw_text, re.I | re.M))
    has_ppval = bool(re.search(r"^\s*PPVAL\b", raw_text, re.I | re.M))
    has_unifac_est = bool(re.search(r"\b(NRTL|UNIQ|WILSON|UNIQUAC)\b.*\bUNIFAC\b", raw_text, re.I))

    # Extract components
    cids: list[str] = []
    in_comp = False
    for _, ln in logical:
        st = ln.strip()
        if not st or st.startswith(";"):
            continue
        first = st.split()[0].upper()
        if not ln[:1].isspace() and first == "COMPONENTS":
            in_comp = True
            rest = st[len("COMPONENTS") :].strip()
            if rest:
                for chunk in rest.split("/"):
                    toks = chunk.strip().split()
                    if toks:
                        cids.append(toks[0].upper())
            continue
        if in_comp:
            if not ln[:1].isspace() and first in TOP_KEYWORDS:
                in_comp = False
                continue
            for chunk in st.split("/"):
                toks = chunk.strip().split()
                if toks:
                    cids.append(toks[0].upper())

    # 1) Syntax guard (.inp)
    if "syntax" in modules and not is_bkp:
        if re.search(r"^PROP-TABLE\s+(PURE-[A-Z0-9_-]*|GENERIC)\b", raw_text, re.I | re.M):
            findings.append(Finding(
                module="syntax", axis="INP_SYNTAX_GUARD", severity=Severity.CRITICAL,
                code="INP_EXPORT4_PROP_TABLE_BLOCKER", target="PROP-TABLE",
                message="Export(4) `PROP-TABLE PURE-*` / `GENERIC` silently blocks `Run2()` from starting `apmain.exe`.",
                fix="Strip `PROP-TABLE PURE-*` sections before `InitFromFile2` (handled automatically by aspen-auto runtime).",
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
                message=f"Component ID(s) exceed Aspen's 9-char limit: {', '.join(too_long[:6])}.",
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

        if re.search(r"^IN-UNITS\s+ENG\b", raw_text, re.I | re.M):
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
        for ln_no, ln in logical:
            st = ln.strip()
            if not st or st.startswith(";"):
                continue
            first = st.split()[0].upper()
            if not ln[:1].isspace() and first == "REACTIONS":
                seen_rxn = True
            elif seen_rxn and not ln[:1].isspace() and first in ("BLOCK", "STREAM", "FLOWSHEET", "PROP-DATA", "PROPERTIES"):
                after_rxn.append(f"{first}@L{ln_no}")
        if after_rxn:
            findings.append(Finding(
                module="syntax", axis="INP_SYNTAX_GUARD", severity=Severity.WARN,
                code="INP_REACTIONS_NOT_LAST", target=", ".join(after_rxn[:4]),
                message=f"Section(s) appear after REACTIONS ({', '.join(after_rxn[:4])}); REACTIONS should be last.",
                fix="Move REACTIONS paragraphs to the end of the .inp file before ';'.",
            ))

    # 2) Property & BIP guard
    if "prop" in modules:
        is_gamma = any(k in opset for k in ("NRTL", "UNIQ", "WILSON"))
        if is_gamma and has_noaspenpcd and not has_bpval and not has_unifac_est and len(cids) >= 2:
            findings.append(Finding(
                module="prop", axis="BIP_SILENT_IDEAL", severity=Severity.CRITICAL,
                code="NOASPENPCD_MISSING_GAMMA_BIPS", target=opset,
                message=(
                    f"`{opset}` with `/ NOASPENPCD` and no explicit `BPVAL` silently zeroes binary parameters "
                    "(gamma = 1, azeotropes vanish) with PER_ERROR = 0."
                ),
                fix="Remove `/ NOASPENPCD` so Aspen loads its licensed databanks, inject explicit `PROP-DATA` `BPVAL`s, or add `ESTIMATE ... UNIFAC`.",
            ))
            # Provide clean-room UNIFAC fallback patch suggestion
            if len(cids) <= 6 and not any(re.search(r"[+-]\d*$", c) for c in cids):
                pname = "UNIQ" if "UNIQ" in opset else "NRTL"
                est_lines = [
                    "ESTIMATE",
                    *[
                        f"    {pname} {cids[i]} {cids[j]} UNIFAC"
                        for i in range(len(cids))
                        for j in range(i + 1, len(cids))
                    ],
                ]
                patch_parts.append("\n".join(est_lines))

        is_lle = phases.upper() in ("LLE", "VLLE") or bool(re.search(r"\b(DECANTER|EXTRACT|L2-COMPS|L2-STAGES)\b", raw_text, re.I))
        if "WILSON" in opset and is_lle:
            findings.append(Finding(
                module="prop", axis="PHASE_MODEL", severity=Severity.CRITICAL,
                code="WILSON_CANNOT_MODEL_LLE", target=opset,
                message="WILSON activity model cannot predict liquid-liquid phase splitting (LLE/VLLE).",
                fix="Switch OptionSet to NRTL or UNIQUAC.",
            ))

        has_acid = any(k in raw_text.upper() for k in ("ACETIC-ACID", "FORMIC-ACID"))
        if has_acid and "HOC" not in opset and opset:
            findings.append(Finding(
                module="prop", axis="VAPOR_DIMERIZATION", severity=Severity.WARN,
                code="CARBOXYLIC_ACID_WITHOUT_HOC", target=opset,
                message="Carboxylic acid detected without Hayden-O'Connell (`-HOC`) vapor association model.",
                fix="Consider switching to `NRTL-HOC` or `UNIQ-HOC`.",
            ))

    # 3) Electrolyte guard
    if "elec" in modules:
        has_ions = any(re.search(r"[+-]\d*$", c) for c in cids)
        is_elec_op = any(k in opset for k in ("ELEC", "ENRTL", "PITZER"))
        if has_ions and opset and not is_elec_op:
            findings.append(Finding(
                module="elec", axis="ELEC_OPSET", severity=Severity.WARN,
                code="IONS_IN_NON_ELECTROLYTE_OPSET", target=opset,
                message=f"Ionic species detected under non-electrolyte method `{opset}` (activity/pH/salting-out unreliable).",
                fix="Switch to `ELECNRTL` + `CHEMISTRY` + `TRUE-COMPS=YES` for rigorous aqueous electrolyte thermodynamics.",
            ))
        if opset == "ENRTL-RK" and not re.search(r"\b(ACIDGAS|GMENCC)\b", raw_text, re.I):
            findings.append(Finding(
                module="elec", axis="ENRTL_RK_COLLAPSE", severity=Severity.CRITICAL,
                code="ENRTL_RK_MISSING_GMENCC", target="ENRTL-RK",
                message="`ENRTL-RK` without `ACIDGAS` databank or explicit `GMENCC` silently collapses to PDH-only (salting-out disappears).",
                fix="Use `ELECNRTL` for general salts, or add `'APESV140 ACIDGAS'` / explicit `GMENCC` `PPVAL` parameters.",
            ))
        if re.search(r"\bGMPTPS\b", raw_text, re.I) and (has_bpval or has_ppval):
            findings.append(Finding(
                module="elec", axis="PITZER_TERNARY", severity=Severity.CRITICAL,
                code="PITZER_GMPTPS_INP_TRAP", target="GMPTPS",
                message="Writing Pitzer ternary `GMPTPS` via `.inp` `BPVAL`/`PPVAL` fails parsing or silently drops 3rd ion `CID2B`.",
                fix="Inject `GMPTPS` via COM `Elements.InsertRow(0, 0)` after loading (`com_patches`).",
            ))

    # 4) Reactor & Kinetics guard
    if "reactor" in modules:
        # Check STOIC lines for element imbalance
        for ln_no, ln in logical:
            m_st = re.match(r"^\s*STOIC\s+(\d+)\s+[A-Z0-9-]+\s+(.+)$", ln, re.I)
            if not m_st:
                continue
            rno, body = m_st.group(1), m_st.group(2)
            el_sum: dict[str, float] = {}
            all_parsed = True
            for part in body.split("/"):
                toks = part.strip().split()
                if len(toks) >= 2:
                    try:
                        coef = float(toks[1])
                    except ValueError:
                        continue
                    parsed = parse_chemical_formula(toks[0])
                    if parsed is None:
                        all_parsed = False
                        break
                    for el, cnt in parsed.items():
                        el_sum[el] = el_sum.get(el, 0.0) + coef * cnt
            if all_parsed and el_sum:
                imbal = {k: round(v, 5) for k, v in el_sum.items() if abs(v) > 1e-3}
                if imbal:
                    findings.append(Finding(
                        module="reactor", axis="STOIC_BALANCE", severity=Severity.CRITICAL,
                        code="REACTOR_STOIC_ATOM_IMBALANCE", target=f"STOIC#{rno}@L{ln_no}",
                        message=f"Reaction STOIC #{rno} at line {ln_no} violates element conservation: {imbal}.",
                        fix="Balance stoichiometric coefficients before importing (Aspen rejects unbalanced STOIC with COM 2041).",
                    ))

        if re.search(r"\bRCSTR\b", raw_text, re.I) and re.search(r"\bSPEC-PHASE\b", raw_text, re.I):
            findings.append(Finding(
                module="reactor", axis="RCSTR_PHASE", severity=Severity.WARN,
                code="RCSTR_INVALID_SPEC_PHASE_KEYWORD", target="RCSTR",
                message="`SPEC-PHASE` is not a valid `.inp` keyword for RCSTR.",
                fix="Set liquid phase via COM patch `\\Data\\Blocks\\<B>\\Input\\PHASE = 'L'`.",
            ))

    # 5) Solids / PSD / NC guard
    if "solids" in modules:
        if re.search(r"^BLOCK\s+(\S+)\s+FLUIDBED\b", raw_text, re.I | re.M) and not re.search(r"\bREACTIONS\s+RXN-ID", raw_text, re.I):
            findings.append(Finding(
                module="solids", axis="FLUIDBED_RXN", severity=Severity.WARN,
                code="FLUIDBED_UNATTACHED_REACTIONS", target="FLUIDBED",
                message="FLUIDBED block has no `REACTIONS RXN-ID` attached (runs inert without chemical reaction).",
                fix="Attach `REACTIONS RXN-ID=<rxn_set>` inside the FLUIDBED block if reactive fluidization is intended.",
            ))
        m_cr = re.search(r"CSS\s*=\s*([0-9.eE+-]+).*?OSS\s*=\s*([0-9.eE+-]+)", raw_text, re.I | re.S)
        if m_cr and float(m_cr.group(1)) >= float(m_cr.group(2)):
            findings.append(Finding(
                module="solids", axis="CRUSHER_GEOM", severity=Severity.CRITICAL,
                code="CRUSHER_CSS_GE_OSS", target="CRUSHER",
                message=f"Crusher closed-side setting CSS ({m_cr.group(1)}) >= open-side setting OSS ({m_cr.group(2)}).",
                fix="Ensure CSS < OSS.",
            ))

    return findings, "\n\n".join(patch_parts)


def _detect_modules(raw_text: str, is_bkp: bool) -> list[str]:
    mods = ([] if is_bkp else ["syntax"]) + ["prop"]
    if re.search(r"\b(ELECNRTL|ENRTL|PITZER|CHEMISTRY|TRUE-COMPS)\b|[A-Z0-9][+-]\d*\b", raw_text, re.I):
        mods.append("elec")
    if re.search(r"\b(RCSTR|RPLUG|RBATCH|RGIBBS|REQUIL|RSTOIC|RYIELD|REACTIONS)\b", raw_text, re.I):
        mods.append("reactor")
    if re.search(r"\b(CRUSHER|SCREEN|CYCLONE|FLUIDBED|DRYER|CFUGE|CIPSD|NCPSD|CISOLID|ULTANAL)\b", raw_text, re.I):
        mods.append("solids")
    return mods


class PreflightService:
    """Standalone Step 5.5 preflight guardrail with optional external KB deep-patch plugin."""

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

        # Optional delegation to external KB preflight plugin if user explicitly configured ASPEN_KB_ROOT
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

        # Standalone Clean-Room 5-module preflight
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
            module_summaries={"engine": "standalone_cleanroom"},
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
