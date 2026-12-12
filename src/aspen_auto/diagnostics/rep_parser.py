"""Structured Aspen Plus .rep diagnostics parser with Layer 1-4 fault classification & repair hints."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import re
from typing import Any

_REPAIR_RULES: list[tuple[str, str, str]] = [
    (
        r"ENTHALPY PARAMETERS ARE MISSING|DHFORM|DHSFRM",
        "LAYER_3_MISSING_THERMO",
        "Add `PROP-DATA USRDEF` with `PROP-LIST DHFORM / DHSFRM` and `PVAL <comp> <value>` (kcal/mol or SI).",
    ),
    (
        r"ZERO REACTION RATE|NO LIQUID PHASE|VAPOR PHASE ONLY",
        "LAYER_3_PHASE_MISMATCH",
        "Check `IN-UNITS MET` (avoid ENG degF flashing) and set `\\Data\\Blocks\\<B>\\Input\\PHASE = 'L'` for liquid RCSTR.",
    ),
    (
        r"DESIGN-SPEC|HIT LOWER BOUND|HIT UPPER BOUND|AT ITS (LOWER|UPPER) LIMIT",
        "LAYER_3_DS_BOUND",
        "Design-Spec hit VARY LIMITS boundary (target outside feasible domain). Widen LIMITS or choose another VARY variable.",
    ),
    (
        r"DID NOT CONVERGE|NOT CONVERGED|FAILED TO CONVERGE|MAX\. ITERATIONS",
        "LAYER_3_CONVERGENCE",
        "Run `Reinit()`, add tear damping (`CONVERGENCE CV WEGSTEIN`), or switch RadFrac algorithm (Inside-Out <-> Newton).",
    ),
    (
        r"EXTRAPOLAT|OUTSIDE TEMPERATURE RANGE|PPSTAT",
        "LAYER_3_THERMO_EXTRAP",
        "Property correlation extrapolated outside fitted T/P range; verify physical validity and disclose in Step 9 report.",
    ),
    (
        r"FLOOD|WEEP|DOWNCOMER|HYDRAULIC",
        "LAYER_3_HYDRAULICS",
        "Run `aspen_diag_hydraulics` to check Bennett-83 flooding, weeping, and downcomer backup boundaries.",
    ),
    (
        r"MASS BALANCE|ELEMENT BALANCE|STOICHIOMETRY",
        "LAYER_1_OR_3_BALANCE",
        "Verify reaction stoichiometry atom balance and run `aspen_balance_verify` (mass + element/atom conservation).",
    ),
]


def parse_rep_diagnostics(
    rep_source: str | Path,
    *,
    is_text: bool = False,
    max_items: int = 25,
) -> dict[str, Any]:
    """Parse an Aspen Plus .rep file or text into compact structured errors, warnings, and repair actions."""
    if is_text:
        text = str(rep_source)
        src_label = "<inline_rep>"
    else:
        p = Path(rep_source).resolve()
        if not p.exists():
            raise FileNotFoundError(f".rep file not found: {p}")
        text = p.read_text(encoding="latin-1", errors="ignore")
        src_label = str(p)

    lines = text.splitlines()
    severe_errors: list[str] = []
    errors: list[str] = []
    warnings_list: list[str] = []
    convergence_notes: list[str] = []
    block_error_section_lines: list[str] = []

    in_err_section = False
    i = 0
    while i < len(lines):
        ln = lines[i]
        st = ln.strip()

        if "ERRORS IN BLOCK CALCULATIONS" in st or "SEVERE ERROR" in st and "FLOWSHEET" in st:
            in_err_section = True
        elif in_err_section and (st.startswith("****") or st.startswith("BLOCK:") and "CALCULATED" in st):
            in_err_section = False

        if in_err_section and st:
            if len(block_error_section_lines) < 40:
                block_error_section_lines.append(st)

        if "*** SEVERE ERROR" in st:
            chunk = [st]
            j = i + 1
            while j < len(lines) and j < i + 6 and lines[j].strip() and not lines[j].strip().startswith("*"):
                chunk.append(lines[j].strip())
                j += 1
            severe_errors.append(" ".join(chunk))
            i = j
            continue

        if "**  ERROR" in st or re.match(r"^\*{2}\s+ERROR\b", st):
            chunk = [st]
            j = i + 1
            while j < len(lines) and j < i + 5 and lines[j].strip() and not lines[j].strip().startswith("*"):
                chunk.append(lines[j].strip())
                j += 1
            errors.append(" ".join(chunk))
            i = j
            continue

        if re.match(r"^\*\s+WARNING\b", st):
            chunk = [st]
            j = i + 1
            while j < len(lines) and j < i + 4 and lines[j].strip() and not lines[j].strip().startswith("*"):
                chunk.append(lines[j].strip())
                j += 1
            warnings_list.append(" ".join(chunk))
            i = j
            continue

        if re.search(
            r"\b(CONVERGED IN \d+ ITERATIONS|NOT CONVERGED|FAILED TO CONVERGE|DID NOT CONVERGE|SIMULATION CALCULATIONS COMPLETED)\b",
            st,
            re.I,
        ):
            if len(convergence_notes) < 25:
                convergence_notes.append(st)

        i += 1

    # Deduplicate while keeping frequency
    warn_counts = Counter(warnings_list)
    dedup_warnings = [{"message": msg, "count": cnt} for msg, cnt in warn_counts.most_common(max_items)]

    combined_diag_text = "\n".join(severe_errors + errors + warnings_list + block_error_section_lines)
    suggestions: list[dict[str, str]] = []
    seen_codes: set[str] = set()
    for pat, code, fix in _REPAIR_RULES:
        if re.search(pat, combined_diag_text, re.I) and code not in seen_codes:
            seen_codes.add(code)
            suggestions.append({"code": code, "fix": fix})

    mentioned_blocks = sorted(
        set(re.findall(r"\bBLOCK\s+([A-Z0-9][A-Z0-9_-]{0,15})\b", combined_diag_text, re.I))
    )[:20]

    if severe_errors or errors:
        status = "ERRORS"
    elif warnings_list:
        status = "WARNINGS"
    else:
        status = "CLEAN"

    return {
        "source": src_label,
        "status": status,
        "line_count": len(lines),
        "severe_error_count": len(severe_errors),
        "error_count": len(errors),
        "warning_count": len(warnings_list),
        "unique_warning_count": len(warn_counts),
        "severe_errors": severe_errors[:max_items],
        "errors": errors[:max_items],
        "top_warnings": dedup_warnings,
        "block_error_excerpt": block_error_section_lines[:20],
        "mentioned_blocks": mentioned_blocks,
        "convergence_notes": convergence_notes,
        "repair_suggestions": suggestions,
        "repair_recommendations": [
            {"layer": s["code"].split("_")[0] + "_" + s["code"].split("_")[1], "code": s["code"], "action": s["fix"]}
            for s in suggestions
        ],
    }


def diagnose_rep_file(rep_path: str | Path, *, max_items: int = 25) -> dict[str, Any]:
    return parse_rep_diagnostics(rep_path, is_text=False, max_items=max_items)


def diagnose_rep_text(rep_text: str, *, max_items: int = 25) -> dict[str, Any]:
    return parse_rep_diagnostics(rep_text, is_text=True, max_items=max_items)
