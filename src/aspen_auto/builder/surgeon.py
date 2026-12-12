"""Verbatim-preserving .inp template surgeon (productionizing scripts/55_verbatim_surgeon.py)."""
from __future__ import annotations

import re
from typing import Any

from .compiler import emit_analysis_section
from .ir_models import AnalysisSpec


def _merge_logical_lines(text: str) -> list[str]:
    """Merge '&' continuation lines into logical Aspen sentences."""
    out: list[str] = []
    buf = ""
    for raw in text.splitlines():
        s = raw.rstrip("\r\n")
        if s.rstrip().endswith("&"):
            buf += s.rstrip()[:-1].rstrip() + " "
        else:
            out.append(buf + s)
            buf = ""
    if buf:
        out.append(buf)
    return out


def prune_reactions_verbatim(
    inp_text: str,
    rxn_set_id: str,
    keep_rxn_nos: list[int],
) -> dict[str, Any]:
    """Prune reactions from an official LHHW/GENERAL/POWERLAW REACTIONS paragraph verbatim.

    Preserves all untouched lines byte-for-byte, deleting only whole logical sentences for excluded
    reaction indices and excising `/ REACNO=n ...` or `/ n ACTIVITY=...` fragments (r19 proven rule).
    """
    keep_set = {int(n) for n in keep_rxn_nos}
    if not keep_set:
        raise ValueError("keep_rxn_nos must contain at least one reaction index.")

    pat = re.compile(rf"^REACTIONS\s+{re.escape(rxn_set_id)}\b", re.I | re.M)
    m = pat.search(inp_text)
    if not m:
        raise ValueError(f"REACTIONS section '{rxn_set_id}' not found in .inp text.")

    start = m.start()
    # Find next top-level section after REACTIONS <id>
    next_sec = re.search(
        r"\n(?=(?:TITLE|IN-UNITS|DEF-STREAMS|DATABANKS|PROP-SOURCES|COMPONENTS|PROPERTIES|"
        r"PROP-DATA|PROP-TABLE|FLOWSHEET|STREAM|BLOCK|SENSITIVITY|DESIGN-SPEC|OPTIMIZATION|"
        r"CALCULATOR|CONVERGENCE|REACTIONS|DISABLE|END|;)\b)",
        inp_text[m.end() :],
        re.I,
    )
    end = (m.end() + next_sec.start() + 1) if next_sec else len(inp_text)
    rxn_block = inp_text[start:end]

    lines = _merge_logical_lines(rxn_block)
    skip_prefix = ("REAC-DATA", "RATE-CON", "STOIC", "POWLAW-EXP", "DFORCE-EXP", "DFORCE-EXP-2")
    kept: list[str] = []
    removed_lines = 0
    excised_fragments = 0

    for ln in lines:
        st = ln.strip()
        m_skip = re.match(rf"^({'|'.join(skip_prefix)})\s+(\d+)\b", st, re.I)
        if m_skip and int(m_skip.group(2)) not in keep_set:
            removed_lines += 1
            continue
        if st.upper().startswith(
            ("DFORCE-EQ-1", "DFORCE-EQ-2", "ADSORP-EXP", "ADSORP-EQTER", "ADSORP-POW", "REAC-ACT")
        ):
            parts = ln.split(" / ")
            head_part = [parts[0]]
            for frag in parts[1:]:
                fm1 = re.match(r"\s*REACNO=(\d+)", frag, re.I)
                if fm1 and int(fm1.group(1)) not in keep_set:
                    excised_fragments += 1
                    continue
                fm2 = re.match(r"\s*(\d+)\s+ACTIVITY=", frag, re.I)
                if fm2 and int(fm2.group(1)) not in keep_set:
                    excised_fragments += 1
                    continue
                head_part.append(frag)
            ln = re.sub(r"\s*/\s*$", "", " / ".join(head_part).rstrip())
        kept.append(ln)

    pruned_block = "\n".join(kept) + "\n"
    new_text = inp_text[:start] + pruned_block + inp_text[end:]
    return {
        "rxn_set_id": rxn_set_id,
        "kept_reactions": sorted(keep_set),
        "removed_sentences": removed_lines,
        "excised_fragments": excised_fragments,
        "inp_text": new_text,
    }


def _insert_before_reactions_or_eof(inp_text: str, block_text: str) -> str:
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
    payload = ["", block_text.strip(), ""]
    if insert_idx is None:
        return "\n".join(lines + payload) + "\n"
    return "\n".join(lines[:insert_idx] + payload + lines[insert_idx:]) + "\n"


def append_analysis_section(inp_text: str, spec: AnalysisSpec | dict[str, Any]) -> str:
    """Compile and safely insert a SENSITIVITY / DESIGN-SPEC / OPTIMIZATION / CALCULATOR / CONVERGENCE section."""
    model = spec if isinstance(spec, AnalysisSpec) else AnalysisSpec.model_validate(spec)
    sec_text = "\n".join(emit_analysis_section(model))
    return _insert_before_reactions_or_eof(inp_text, sec_text)


def append_disable_section(inp_text: str, kind: str, ids: list[str]) -> str:
    """Safely insert a `DISABLE` paragraph (e.g. disabling an existing SENSITIVITY or DESIGN-SPEC)."""
    entries = "\n".join(f"    {kind.upper()} {i.strip().upper()}" for i in ids if i.strip())
    return _insert_before_reactions_or_eof(inp_text, f"DISABLE\n{entries}")
