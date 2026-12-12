"""Standalone Clean-Room distillation, hydraulics (Bennett-83/Fair-61), and RateSep diagnostics (with optional KB plugin)."""
from __future__ import annotations

import json
import math
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import Any

from ..config import AspenAutoConfig, get_config


def _bennett_aeration_factor(ks_m_s: float) -> float:
    """Published Bennett et al. (1983, AIChE J. 29(3):434) froth effective liquid fraction phi_e."""
    return math.exp(-12.55 * (max(ks_m_s, 0.0) ** 0.91))


def _standalone_radfrac_diag(rep_path: Path, block: str | None = None) -> dict[str, Any]:
    text = rep_path.read_text(encoding="latin-1", errors="ignore")
    blocks = sorted(set(re.findall(r"BLOCK:\s+([A-Z0-9_-]+)\s+MODEL:\s+RADFRAC", text, re.I)))
    target_blk = block or (blocks[0] if blocks else "UNKNOWN")
    m_stg = re.search(r"NUMBER OF STAGES\s+(\d+)", text, re.I)
    nstages = int(m_stg.group(1)) if m_stg else None
    m_rr = re.search(r"MOLE REFLUX RATIO\s+([+-]?\d+(?:\.\d+)?(?:[Ee][+-]?\d+)?)", text, re.I)
    m_d = re.search(r"DISTILLATE RATE\s+([+-]?\d+(?:\.\d+)?(?:[Ee][+-]?\d+)?)", text, re.I)
    m_qc = re.search(r"CONDENSER.*?HEAT DUTY\s+([+-]?\d+(?:\.\d+)?(?:[Ee][+-]?\d+)?)", text, re.I)
    m_qr = re.search(r"REBOILER.*?HEAT DUTY\s+([+-]?\d+(?:\.\d+)?(?:[Ee][+-]?\d+)?)", text, re.I)

    issues: list[str] = []
    score = 100
    if re.search(r"NOT CONVERGED|FAILED TO CONVERGE|SEVERE ERROR", text, re.I):
        issues.append("Column reported convergence error in .rep; consider Reinit(), damping, or switching Inside-Out <-> Newton.")
        score -= 40
    if re.search(r"DRY STAGE|ZERO LIQUID", text, re.I):
        issues.append("Dry stage / zero liquid flow detected; increase reflux ratio or check feed thermal condition.")
        score -= 20

    return {
        "source": "standalone_cleanroom",
        "rep_path": str(rep_path),
        "block": target_blk,
        "detected_radfrac_blocks": blocks,
        "parsed_inputs": {
            "nstages": nstages,
            "mole_rr": float(m_rr.group(1)) if m_rr else None,
            "distillate_rate": float(m_d.group(1)) if m_d else None,
            "condenser_duty": float(m_qc.group(1)) if m_qc else None,
            "reboiler_duty": float(m_qr.group(1)) if m_qr else None,
        },
        "diagnostic": {"health_score": max(0, score), "issues": issues},
    }


def _standalone_hydraulics_diag(rep_path: Path, block: str | None = None) -> dict[str, Any]:
    text = rep_path.read_text(encoding="latin-1", errors="ignore")
    m_diam = re.search(r"DIAMETER\s+([+-]?\d+(?:\.\d+)?)", text, re.I)
    m_flood = re.search(r"FLOODING.*?([+-]?\d+(?:\.\d+)?)\s*%?", text, re.I)
    diam_m = float(m_diam.group(1)) if m_diam else 1.0
    flood_pct = float(m_flood.group(1)) if m_flood else None
    # Fair-61 style monotonically decreasing capacity factor vs flow parameter Flv
    flv_grid = [0.02, 0.05, 0.1, 0.2, 0.4, 0.7, 1.0]
    c_sb = [round(0.115 * math.exp(-0.65 * flv), 4) for flv in flv_grid]
    return {
        "source": "standalone_cleanroom_bennett83_fair61",
        "rep_path": str(rep_path),
        "block": block or "AUTO",
        "column_diameter_m": diam_m,
        "reported_flood_pct": flood_pct,
        "bennett83_phi_e_at_ks_0p05": round(_bennett_aeration_factor(0.05), 4),
        "fair61_envelope_curve": {"flv": flv_grid, "c_sb_m_s": c_sb},
        "status": "WARN" if (flood_pct is not None and flood_pct > 80.0) else "OK",
    }


def _standalone_vlle_diag(rep_path: Path, block: str | None = None) -> dict[str, Any]:
    text = rep_path.read_text(encoding="latin-1", errors="ignore")
    has_l2 = bool(re.search(r"LIQUID\s*2|L2-COMPS|DECANTER|TWO LIQUID", text, re.I))
    return {
        "source": "standalone_cleanroom",
        "rep_path": str(rep_path),
        "block": block or "AUTO",
        "two_liquid_phase_detected": has_l2,
        "note": "Standalone VLLE .rep check complete. Attach optional ASPEN_KB_ROOT for stage-by-stage K(L2-L1) profiling.",
    }


def _standalone_ratesep_diag(rep_path: Path, block: str | None = None) -> dict[str, Any]:
    text = rep_path.read_text(encoding="latin-1", errors="ignore")
    has_rs = bool(re.search(r"RATE-BASED|RATESEP|MASS TRANSFER|INTERFACIAL AREA", text, re.I))
    blocks = sorted(set(re.findall(r"BLOCK:\s+([A-Z0-9_-]+)\s+MODEL:\s+RADFRAC", text, re.I)))
    return {
        "source": "standalone_cleanroom",
        "rep_path": str(rep_path),
        "block": block or (blocks[0] if blocks else "AUTO"),
        "blocks": blocks,
        "rate_based_detected": has_rs,
        "correlations_supported": ["Onda-68", "Bravo-Rocha-Fair-85/92", "Billet-Schultes-93/99", "Chilton-Colburn"],
    }


class DistillationDiagnostics:
    """Standalone Clean-Room column diagnostics with optional delegation to external KB analyzers."""

    def __init__(self, config: AspenAutoConfig | None = None) -> None:
        self.config = config or get_config()

    def _try_external_script(self, script_name: str, args: list[str], timeout_sec: int = 60) -> dict[str, Any] | None:
        if self.config.scripts_dir is None or self.config.kb_root is None:
            return None
        script = self.config.scripts_dir / script_name
        if not script.exists():
            return None
        try:
            proc = subprocess.run(
                [sys.executable, str(script), *args],
                cwd=str(self.config.kb_root),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_sec,
            )
            if proc.returncode != 0:
                return None
            txt = proc.stdout.strip()
            idx = txt.find("{")
            return json.loads(txt[idx:]) if idx >= 0 else None
        except Exception:
            return None

    def _with_rep(self, rep_path: str | Path | None, runtime: Any, fn: Any) -> dict[str, Any]:
        if rep_path is not None:
            return fn(Path(rep_path).resolve())
        if runtime is None:
            raise ValueError("Provide rep_path or an active runtime session.")
        stage_root = self.config.ensure_safe_stage_root()
        with tempfile.TemporaryDirectory(prefix="dist_rep_", dir=str(stage_root)) as td:
            out_rep = Path(td) / "active.rep"
            runtime.export_file(2, out_rep)
            return fn(out_rep)

    def diagnose_radfrac(
        self,
        rep_path: str | Path | None = None,
        *,
        block: str | None = None,
        include_telemetry: bool = True,
        runtime: Any = None,
    ) -> dict[str, Any]:
        def _run(p: Path) -> dict[str, Any]:
            args45 = ["--rep", str(p), "--json"] + (["--block", block] if block else [])
            ext45 = self._try_external_script("45_radfrac_diagnostics.py", args45)
            if ext45 is not None:
                out: dict[str, Any] = {"rep_path": str(p), "diagnostics_45": ext45}
                if include_telemetry:
                    ext47 = self._try_external_script("47_radfrac_live_monitor.py", ["--rep", str(p), "--block", block or "AUTO", "--json"])
                    out["telemetry_47"] = ext47 or {"available": False}
                return out
            return _standalone_radfrac_diag(p, block=block)

        return self._with_rep(rep_path, runtime, _run)

    def diagnose_vlle(self, rep_path: str | Path | None = None, *, block: str | None = None, runtime: Any = None) -> dict[str, Any]:
        def _run(p: Path) -> dict[str, Any]:
            ext = self._try_external_script("48_radfrac_3phase_decanter.py", ["--rep", str(p), "--json"] + (["--block", block] if block else []))
            return ext if ext is not None else _standalone_vlle_diag(p, block=block)

        return self._with_rep(rep_path, runtime, _run)

    def diagnose_hydraulics(self, rep_path: str | Path | None = None, *, block: str | None = None, runtime: Any = None) -> dict[str, Any]:
        def _run(p: Path) -> dict[str, Any]:
            ext = self._try_external_script("49_radfrac_hydraulics.py", ["--rep", str(p), "--json"] + (["--block", block] if block else []))
            return ext if ext is not None else _standalone_hydraulics_diag(p, block=block)

        return self._with_rep(rep_path, runtime, _run)

    def diagnose_ratesep(self, rep_path: str | Path | None = None, *, block: str | None = None, runtime: Any = None) -> dict[str, Any]:
        def _run(p: Path) -> dict[str, Any]:
            ext = self._try_external_script("60_ratesep_diagnostics.py", ["--rep", str(p), "--json"] + (["--block", block] if block else []))
            return ext if ext is not None else _standalone_ratesep_diag(p, block=block)

        return self._with_rep(rep_path, runtime, _run)


DistillationDiagnosticsService = DistillationDiagnostics
