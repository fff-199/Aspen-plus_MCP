"""Automated COM 2041 binary-search .inp parse-failure bisector."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import tempfile
from typing import Any, Callable

from ..config import AspenAutoConfig, get_config

# Skeleton sections needed for a minimally parseable Aspen .inp header
HEADER_KEYWORDS = {
    "TITLE",
    "DESCRIPTION",
    "DYNAMICS",
    "IN-UNITS",
    "OUT-UNITS",
    "DEF-STREAMS",
    "DATABANKS",
    "PROP-SOURCES",
    "COMPONENTS",
    "CISOLID",
    "CISOLID-COMPS",
    "NC-COMPS",
    "PROPERTIES",
    "CHEMISTRY",
    "HENRY-COMPS",
    "FLOWSHEET",
}

TOP_KEYWORDS = HEADER_KEYWORDS | {
    "PROP-SET",
    "PROP-DATA",
    "PROP-TABLE",
    "PROP-REPLACE",
    "ESTIMATE",
    "STREAM",
    "BLOCK",
    "EO-CONV-OPTIONS",
    "EO-CONV-OPTI",
    "DESIGN-SPEC",
    "OPTIMIZATION",
    "SENSITIVITY",
    "CALCULATOR",
    "CONVERGENCE",
    "TEAR",
    "SEQUENCE",
    "STREAM-REPOR",
    "REPORT",
    "HISTORY",
    "RUN-CONTROL",
    "SIM-OPTIONS",
    "SYS-OPTIONS",
    "REACTIONS",
    "DISABLE",
    "END",
}


@dataclass
class InpSection:
    keyword: str
    header_line: str
    lines: list[str]
    start_line: int

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


def split_inp_sections(inp_text: str) -> list[InpSection]:
    """Split raw .inp text into top-level logical paragraphs while preserving comments/indent."""
    sections: list[InpSection] = []
    cur: InpSection | None = None
    for idx, raw in enumerate(inp_text.splitlines(), 1):
        st = raw.strip()
        if not st or st.startswith(";"):
            if cur is not None:
                cur.lines.append(raw)
            continue
        first = st.split()[0].upper()
        if not raw[0].isspace() and first in TOP_KEYWORDS:
            cur = InpSection(keyword=first, header_line=st, lines=[raw], start_line=idx)
            sections.append(cur)
        else:
            if cur is None:
                cur = InpSection(keyword="PREAMBLE", header_line=st, lines=[raw], start_line=idx)
                sections.append(cur)
            else:
                cur.lines.append(raw)
    return sections


def _join_sections(sections: list[InpSection]) -> str:
    return "\n\n".join(s.text.rstrip() for s in sections) + "\n;\n"


def _default_com_validator(config: AspenAutoConfig, pre_kill_wait: float = 5.0) -> Callable[[str], tuple[bool, str]]:
    """Build a real InitFromFile2 validator using isolated pure-ASCII staging."""
    from .worker import AspenRuntimeManager

    def _validate(candidate_inp: str) -> tuple[bool, str]:
        stage_root = config.ensure_safe_stage_root()
        mgr = AspenRuntimeManager(config)
        with tempfile.TemporaryDirectory(prefix="bisect_", dir=str(stage_root)) as td:
            p = Path(td) / "probe.inp"
            p.write_text(candidate_inp, encoding="utf-8")
            try:
                mgr.open_session(
                    p,
                    visible=False,
                    pre_kill_wait=pre_kill_wait,
                    max_init_retries=0,
                    strip_prop_tables=False,
                )
                return True, "OK"
            except Exception as exc:
                return False, str(exc)
            finally:
                try:
                    mgr.close_session(post_kill_wait=1.0)
                except Exception:
                    pass

    return _validate


def bisect_inp_parse_failure(
    inp_text: str,
    *,
    validator_fn: Callable[[str], tuple[bool, str]] | None = None,
    config: AspenAutoConfig | None = None,
    max_trials: int = 18,
    pre_kill_wait: float = 5.0,
) -> dict[str, Any]:
    """Isolate the minimal failing section (and offending sentence) of an .inp file via binary search."""
    cfg = config or get_config()
    validate = validator_fn or _default_com_validator(cfg, pre_kill_wait=pre_kill_wait)

    sections = split_inp_sections(inp_text)
    trials: list[dict[str, Any]] = []

    def _run_trial(label: str, text: str) -> tuple[bool, str]:
        if len(trials) >= max_trials:
            raise StopIteration("max_trials reached")
        ok, msg = validate(text)
        trials.append({"trial": len(trials) + 1, "label": label, "ok": ok, "error": "" if ok else msg[:240]})
        return ok, msg

    # 1. Test full input first
    ok_full, msg_full = _run_trial("full", inp_text)
    if ok_full:
        return {
            "status": "VALID",
            "message": "Full .inp parsed cleanly; no COM 2041 parse error detected.",
            "trials_run": len(trials),
            "trials": trials,
        }

    # Partition into base header sections and body/tail sections
    base_secs = [s for s in sections if s.keyword in HEADER_KEYWORDS or s.keyword == "PREAMBLE"]
    tail_secs = [s for s in sections if s not in base_secs]

    # 2. Check if base skeleton itself fails
    ok_base, msg_base = _run_trial("base_skeleton", _join_sections(base_secs))
    if not ok_base:
        # Linear/binary isolate within base sections (usually <= 10)
        lo, hi = 0, len(base_secs) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            try:
                ok_m, _ = _run_trial(f"base[0..{mid}]", _join_sections(base_secs[: mid + 1]))
            except StopIteration:
                break
            if ok_m:
                lo = mid + 1
            else:
                hi = mid
        culprit = base_secs[lo] if base_secs else None
        return {
            "status": "ISOLATED_IN_HEADER",
            "culprit_section": {
                "keyword": culprit.keyword,
                "header": culprit.header_line,
                "start_line": culprit.start_line,
                "text": culprit.text,
            }
            if culprit
            else None,
            "full_error": msg_full[:300],
            "base_error": msg_base[:300],
            "trials_run": len(trials),
            "trials": trials,
        }

    # 3. Binary search over tail sections to find first failing prefix base + tail[0..k]
    if not tail_secs:
        return {
            "status": "UNISOLATED",
            "message": "Base skeleton passed and no tail sections found.",
            "trials_run": len(trials),
            "trials": trials,
        }

    lo, hi = 0, len(tail_secs) - 1
    while lo < hi:
        mid = (lo + hi) // 2
        cand = _join_sections(base_secs + tail_secs[: mid + 1])
        try:
            ok_m, _ = _run_trial(f"tail[0..{mid}]", cand)
        except StopIteration:
            break
        if ok_m:
            lo = mid + 1
        else:
            hi = mid

    culprit_sec = tail_secs[lo]
    prefix_ok_secs = base_secs + tail_secs[:lo]

    # 4. Sentence-level bisection inside the culprit section (keep its header line + bisect body lines)
    culprit_sentence: str | None = None
    body_lines = [ln for ln in culprit_sec.lines[1:] if ln.strip() and not ln.strip().startswith(";")]
    if len(body_lines) >= 2:
        s_lo, s_hi = 0, len(body_lines) - 1
        while s_lo < s_hi:
            s_mid = (s_lo + s_hi) // 2
            partial_sec = InpSection(
                keyword=culprit_sec.keyword,
                header_line=culprit_sec.header_line,
                lines=[culprit_sec.lines[0]] + body_lines[: s_mid + 1],
                start_line=culprit_sec.start_line,
            )
            try:
                ok_s, _ = _run_trial(
                    f"sec({culprit_sec.header_line})[0..{s_mid}]",
                    _join_sections(prefix_ok_secs + [partial_sec]),
                )
            except StopIteration:
                break
            if ok_s:
                s_lo = s_mid + 1
            else:
                s_hi = s_mid
        culprit_sentence = body_lines[s_lo].strip()
    elif len(body_lines) == 1:
        culprit_sentence = body_lines[0].strip()

    return {
        "status": "ISOLATED",
        "culprit_section": {
            "index_in_tail": lo,
            "keyword": culprit_sec.keyword,
            "header": culprit_sec.header_line,
            "start_line": culprit_sec.start_line,
            "text": culprit_sec.text,
        },
        "culprit_sentence": culprit_sentence,
        "full_error": msg_full[:300],
        "trials_run": len(trials),
        "trials": trials,
    }
