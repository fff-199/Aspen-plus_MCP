"""Full Clean-Room published-literature distillation diagnostics (RadFrac, VLLE, Bennett-83/Fair-61 Hydraulics, RateSep)."""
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

_FLOAT_RE = r"[+-]?\d+(?:\.\d+)?(?:[EeDd][+-]?\d+)?"


def _parse_f(s: str) -> float:
    return float(s.replace("D", "E").replace("d", "e"))


# ======================================================================
# 1. Published Tray Hydraulics Correlations (Bennett-1983 & Fair-1961)
# ======================================================================
def bennett_aeration_factor(ks_m_s: float) -> float:
    """Bennett, Agrawal & Cook (1983, AIChE J. 29(3):434): effective froth liquid fraction phi_e."""
    return math.exp(-12.55 * (max(ks_m_s, 0.0) ** 0.91))


def bennett_weir_coeff(weir_height_m: float) -> float:
    """Bennett et al. (1983): Francis-type weir aeration coefficient C."""
    return 0.50 + 0.438 * math.exp(-137.8 * max(weir_height_m, 0.0))


def bennett_clear_liquid_height(
    *,
    weir_height_m: float,
    weir_length_m: float,
    liquid_flow_m3_s: float,
    ks_m_s: float,
) -> dict[str, float]:
    """Compute froth aeration factor phi_e, Francis crest h_ow, and clear liquid height h_cl (Bennett 1983)."""
    phi_e = max(0.05, bennett_aeration_factor(ks_m_s))
    c_w = bennett_weir_coeff(weir_height_m)
    q_l = max(liquid_flow_m3_s, 1e-9)
    lw = max(weir_length_m, 0.05)
    h_ow = c_w * ((q_l / (lw * phi_e)) ** (2.0 / 3.0))
    h_cl = phi_e * (weir_height_m + h_ow)
    return {
        "phi_e": round(phi_e, 5),
        "weir_coeff_C": round(c_w, 5),
        "h_ow_m": round(h_ow, 5),
        "h_cl_m": round(h_cl, 5),
    }


def fair_csb_factor(flv: float, tray_spacing_m: float = 0.6096, surface_tension_mN_m: float = 20.0) -> float:
    """Fair (1961) flooding capacity factor C_sb (m/s), monotonically decreasing with flow parameter F_lv."""
    # Classic smooth correlation matching Fair chart (ts = 24 in = 0.6096 m baseline)
    flv_c = max(0.01, min(flv, 2.0))
    ts_scale = (max(tray_spacing_m, 0.25) / 0.6096) ** 0.5
    c_base = (0.0432 + 0.088 * math.exp(-1.55 * (flv_c ** 0.62))) * ts_scale
    sigma_corr = (max(surface_tension_mN_m, 5.0) / 20.0) ** 0.2
    return c_base * sigma_corr


def compute_tray_operating_envelope(
    *,
    diameter_m: float = 1.0,
    tray_spacing_m: float = 0.6096,
    weir_height_m: float = 0.0508,
    downcomer_area_frac: float = 0.12,
    hole_area_frac: float = 0.10,
    rho_v_kg_m3: float = 2.5,
    rho_l_kg_m3: float = 750.0,
    surface_tension_mN_m: float = 20.0,
    op_qv_m3_s: float | None = None,
    op_ql_m3_s: float | None = None,
    flood_design_factor: float = 0.80,
) -> dict[str, Any]:
    """Calculate 5-boundary safe tray operating envelope & dynamic ASCII load diagram (Bennett-83 + Fair-61)."""
    a_col = math.pi * (diameter_m ** 2) / 4.0
    a_dc = a_col * downcomer_area_frac
    a_net = a_col - a_dc
    a_active = a_col - 2.0 * a_dc
    a_hole = max(a_active * hole_area_frac, 1e-4)
    weir_len = 0.72 * diameter_m

    # Evaluate along a grid of liquid flow rates Q_L (m3/s)
    ql_max_dc = max(a_dc * 0.12, 0.005)  # ~0.12 m/s clear-liquid downcomer velocity cap
    n_pts = 10
    ql_grid = [round(ql_max_dc * (0.08 + 0.92 * i / (n_pts - 1)), 6) for i in range(n_pts)]
    qv_jet_80: list[float] = []
    qv_weep: list[float] = []
    qv_spray: list[float] = []
    flv_list: list[float] = []

    buoy = math.sqrt(max(rho_l_kg_m3 - rho_v_kg_m3, 10.0) / max(rho_v_kg_m3, 0.05))
    for ql in ql_grid:
        # Iterative Fair F_lv -> Q_v_flood (80% jet flood)
        qv_est = 0.08 * buoy * a_net * flood_design_factor
        for _ in range(6):
            flv = (ql * rho_l_kg_m3) / max(qv_est * rho_v_kg_m3, 1e-9) * math.sqrt(rho_v_kg_m3 / rho_l_kg_m3)
            csb = fair_csb_factor(flv, tray_spacing_m, surface_tension_mN_m)
            qv_est = flood_design_factor * csb * buoy * a_net
        flv_final = (ql * rho_l_kg_m3) / max(qv_est * rho_v_kg_m3, 1e-9) * math.sqrt(rho_v_kg_m3 / rho_l_kg_m3)
        flv_list.append(round(flv_final, 4))
        qv_jet_80.append(round(qv_est, 5))

        # Weeping limit: minimum hole kinetic factor F_h ~ 8-10 Pa^0.5
        uh_min = 9.0 / math.sqrt(max(rho_v_kg_m3, 0.05))
        qv_weep.append(round(uh_min * a_hole, 5))

        # Spray regime transition (high vapor / low liquid load)
        qv_spray.append(round(0.35 * qv_est + 0.45 * uh_min * a_hole, 5))

    # Evaluate actual operating point if supplied
    op_point = None
    if op_qv_m3_s is not None and op_ql_m3_s is not None:
        u_net = op_qv_m3_s / max(a_net, 1e-4)
        ks = u_net * math.sqrt(rho_v_kg_m3 / max(rho_l_kg_m3 - rho_v_kg_m3, 10.0))
        b83 = bennett_clear_liquid_height(
            weir_height_m=weir_height_m,
            weir_length_m=weir_len,
            liquid_flow_m3_s=op_ql_m3_s,
            ks_m_s=ks,
        )
        flv_op = (op_ql_m3_s * rho_l_kg_m3) / max(op_qv_m3_s * rho_v_kg_m3, 1e-9) * math.sqrt(rho_v_kg_m3 / rho_l_kg_m3)
        csb_op = fair_csb_factor(flv_op, tray_spacing_m, surface_tension_mN_m)
        qv_flood_100 = csb_op * buoy * a_net
        flood_pct = (op_qv_m3_s / max(qv_flood_100, 1e-9)) * 100.0
        dc_pct = (op_ql_m3_s / max(ql_max_dc, 1e-9)) * 100.0
        weep_ratio = op_qv_m3_s / max(qv_weep[0], 1e-9)
        op_point = {
            "qv_m3_s": round(op_qv_m3_s, 5),
            "ql_m3_s": round(op_ql_m3_s, 6),
            "flv": round(flv_op, 4),
            "flood_pct": round(flood_pct, 2),
            "downcomer_load_pct": round(dc_pct, 2),
            "weep_margin_ratio": round(weep_ratio, 2),
            "bennett83": b83,
            "in_safe_envelope": (flood_pct <= 80.0) and (dc_pct <= 85.0) and (weep_ratio >= 1.0),
        }

    # Build dynamic ASCII operating diagram (14 rows x 44 cols)
    rows_n, cols_n = 14, 44
    qv_max_plot = max(max(qv_jet_80) * 1.15, (op_qv_m3_s or 0.0) * 1.15, 0.1)
    ql_max_plot = max(ql_max_dc * 1.15, (op_ql_m3_s or 0.0) * 1.15, 1e-4)
    grid = [[" " for _ in range(cols_n)] for _ in range(rows_n)]

    def _plot(ql_v: float, qv_v: float, ch: str) -> None:
        c = max(0, min(cols_n - 1, int(round((ql_v / ql_max_plot) * (cols_n - 1)))))
        r = max(0, min(rows_n - 1, rows_n - 1 - int(round((qv_v / qv_max_plot) * (rows_n - 1)))))
        grid[r][c] = ch

    for ql, qj, qw in zip(ql_grid, qv_jet_80, qv_weep):
        _plot(ql, qj, "J")
        _plot(ql, qw, "W")
    for r in range(rows_n):
        c_dc = max(0, min(cols_n - 1, int(round((ql_max_dc / ql_max_plot) * (cols_n - 1)))))
        if grid[r][c_dc] == " ":
            grid[r][c_dc] = "D"
    if op_qv_m3_s is not None and op_ql_m3_s is not None:
        _plot(op_ql_m3_s, op_qv_m3_s, "*")

    diag_lines = [f"Qv (0..{qv_max_plot:.2f} m3/s) vs Ql (0..{ql_max_plot:.4f} m3/s)"]
    for r_idx, row in enumerate(grid):
        diag_lines.append(f"{qv_max_plot * (rows_n - 1 - r_idx) / (rows_n - 1):6.2f} |" + "".join(row))
    diag_lines.append("       +" + "-" * cols_n)
    diag_lines.append("Legend: J=80% Jet Flood, D=Downcomer Limit, W=Weeping Limit, *=Operating Point")

    return {
        "geometry": {
            "diameter_m": diameter_m,
            "tray_spacing_m": tray_spacing_m,
            "weir_height_m": weir_height_m,
            "active_area_m2": round(a_active, 4),
            "net_area_m2": round(a_net, 4),
            "downcomer_area_m2": round(a_dc, 4),
        },
        "limits": {
            "downcomer_ql_max_m3_s": round(ql_max_dc, 6),
            "curves_data": {
                "ql_m3_s": ql_grid,
                "flv": flv_list,
                "jet_flood_qv_m3_s": qv_jet_80,
                "weeping_qv_m3_s": qv_weep,
                "spray_qv_m3_s": qv_spray,
            },
        },
        "operating_point": op_point,
        "ascii_diagram": "\n".join(diag_lines),
    }


# ======================================================================
# 2. Published RateSep Mass-Transfer Correlations (Onda-68, BRF-85, Chilton-Colburn)
# ======================================================================
def onda_1968_mass_transfer(
    *,
    u_l_m_s: float,
    u_g_m_s: float,
    rho_l: float,
    mu_l: float,
    d_l: float,
    sigma_l: float,
    rho_g: float,
    mu_g: float,
    d_g: float,
    a_t_m2_m3: float = 150.0,
    d_p_m: float = 0.038,
    sigma_c_n_m: float = 0.075,
) -> dict[str, float]:
    """Onda, Takeuchi & Okumoto (1968, J. Chem. Eng. Japan 1(1):56) random-packing k_L, k_G, a_e."""
    g = 9.80665
    l_mass = max(u_l_m_s * rho_l, 1e-9)
    g_mass = max(u_g_m_s * rho_g, 1e-9)
    re_l = l_mass / max(a_t_m2_m3 * mu_l, 1e-12)
    fr_l = (a_t_m2_m3 * (l_mass ** 2)) / max((rho_l ** 2) * g, 1e-12)
    we_l = (l_mass ** 2) / max(rho_l * sigma_l * a_t_m2_m3, 1e-12)

    wet_frac = 1.0 - math.exp(
        -1.45 * ((sigma_c_n_m / max(sigma_l, 1e-6)) ** 0.75)
        * (re_l ** 0.1)
        * (fr_l ** -0.05)
        * (we_l ** 0.2)
    )
    wet_frac = max(0.05, min(1.0, wet_frac))
    a_e = a_t_m2_m3 * wet_frac

    sc_l = mu_l / max(rho_l * d_l, 1e-15)
    k_l = (
        0.0051
        * ((l_mass / max(a_e * mu_l, 1e-12)) ** (2.0 / 3.0))
        * (sc_l ** -0.5)
        * ((a_t_m2_m3 * d_p_m) ** 0.4)
        * (((rho_l / max(mu_l * g, 1e-12)) ** (-1.0 / 3.0)))
    )

    c_g = 5.23 if d_p_m >= 0.015 else 2.0
    re_g = g_mass / max(a_t_m2_m3 * mu_g, 1e-12)
    sc_g = mu_g / max(rho_g * d_g, 1e-15)
    k_g = c_g * (re_g ** 0.7) * (sc_g ** (1.0 / 3.0)) * ((a_t_m2_m3 * d_p_m) ** -2.0) * a_t_m2_m3 * d_g

    return {
        "wetted_fraction": round(wet_frac, 4),
        "a_e_m2_m3": round(a_e, 3),
        "k_l_m_s": float(f"{k_l:.4e}"),
        "k_g_m_s": float(f"{k_g:.4e}"),
        "re_l": round(re_l, 3),
        "re_g": round(re_g, 3),
    }


def chilton_colburn_ht_coeff(*, k_g_m_s: float, rho_g: float, cp_g_j_kg_k: float, k_th_g: float, d_g: float) -> float:
    """Chilton-Colburn analogy (j_H = j_D): gas-film heat transfer coefficient h_G (W/m2-K)."""
    alpha_g = k_th_g / max(rho_g * cp_g_j_kg_k, 1e-12)
    lewis = max(alpha_g / max(d_g, 1e-12), 1e-6)
    return k_g_m_s * rho_g * cp_g_j_kg_k * (lewis ** (2.0 / 3.0))


# ======================================================================
# 3. Full Clean-Room .rep Parsers (RadFrac, VLLE, Hydraulics, RateSep)
# ======================================================================
def _parse_radfrac_stage_profiles(text: str) -> list[dict[str, Any]]:
    """Parse Aspen Plus .rep RadFrac stage profile table (Stage, Temp, Pres, L-Flow, V-Flow, Duty)."""
    profiles: list[dict[str, Any]] = []
    # Match numeric stage rows under *** PROFILES ***:  1   81.5   1.013   ...
    in_prof = False
    for ln in text.splitlines():
        st = ln.strip()
        if re.search(r"\*{3}\s+PROFILES\s+\*{3}|STAGE\s+TEMPERATURE\s+PRESSURE", st, re.I):
            in_prof = True
            continue
        if in_prof:
            if st.startswith("****") or (profiles and re.match(r"^[A-Z]{4,}", st)):
                if len(profiles) >= 2:
                    break
            m = re.match(
                rf"^(\d+)\s+({_FLOAT_RE})\s+({_FLOAT_RE})\s+({_FLOAT_RE})\s+({_FLOAT_RE})",
                st,
            )
            if m:
                stg = int(m.group(1))
                if 1 <= stg <= 500:
                    profiles.append(
                        {
                            "stage": stg,
                            "T": _parse_f(m.group(2)),
                            "P": _parse_f(m.group(3)),
                            "Q_or_L": _parse_f(m.group(4)),
                            "L_or_V": _parse_f(m.group(5)),
                        }
                    )
    return profiles


def _standalone_radfrac_diag(rep_path: Path, block: str | None = None) -> dict[str, Any]:
    text = rep_path.read_text(encoding="latin-1", errors="ignore")
    blocks = sorted(set(re.findall(r"BLOCK:\s+([A-Z0-9_-]+)\s+MODEL:\s+RADFRAC", text, re.I)))
    target_blk = block or (blocks[0] if blocks else "UNKNOWN")

    m_stg = re.search(r"NUMBER OF STAGES\s+(\d+)", text, re.I)
    m_rr = re.search(r"(?:MOLE\s+)?REFLUX RATIO\s+(" + _FLOAT_RE + r")", text, re.I)
    m_d = re.search(r"DISTILLATE(?:\s+TO\s+FEED|\s+RATE)\s+(" + _FLOAT_RE + r")", text, re.I)
    m_qc = re.search(r"CONDENSER.*?HEAT DUTY\s+(" + _FLOAT_RE + r")", text, re.I)
    m_qr = re.search(r"REBOILER.*?HEAT DUTY\s+(" + _FLOAT_RE + r")", text, re.I)

    profiles = _parse_radfrac_stage_profiles(text)
    nstages = int(m_stg.group(1)) if m_stg else (len(profiles) if profiles else None)

    issues: list[str] = []
    recommendations: list[str] = []
    score = 100

    if re.search(r"NOT CONVERGED|FAILED TO CONVERGE|\*\*\*\s*SEVERE ERROR", text, re.I):
        issues.append("Column reported convergence error in .rep.")
        recommendations.append("Try `Reinit()`, increase `MAXOL=80`, or switch algorithm `Inside-Out <-> Newton`.")
        score -= 40
    if re.search(r"DRY STAGE|ZERO LIQUID", text, re.I):
        issues.append("Dry stage / zero liquid flow detected.")
        recommendations.append("Increase reflux ratio or check feed stage thermal condition.")
        score -= 20

    # Profile-based checks: temperature dead zones & inversions
    dead_zones: list[tuple[int, int]] = []
    temp_inversions: list[int] = []
    if len(profiles) >= 4:
        run_start: int | None = None
        for i in range(1, len(profiles)):
            dt = profiles[i]["T"] - profiles[i - 1]["T"]
            if abs(dt) < 0.05:
                if run_start is None:
                    run_start = profiles[i - 1]["stage"]
            else:
                if run_start is not None and (profiles[i - 1]["stage"] - run_start) >= 3:
                    dead_zones.append((run_start, profiles[i - 1]["stage"]))
                run_start = None
            if dt < -0.5:
                temp_inversions.append(profiles[i]["stage"])
        if dead_zones:
            issues.append(f"Isothermal pinch/dead zone detected across stages {dead_zones}.")
            recommendations.append("Consider reducing excess stages or relocating feed stage.")
            score -= 10
        if temp_inversions:
            issues.append(f"Temperature inversion detected at stage(s) {temp_inversions[:5]}.")
            score -= 10

    return {
        "source": "standalone_cleanroom_full",
        "rep_path": str(rep_path),
        "block": target_blk,
        "detected_radfrac_blocks": blocks,
        "parsed_inputs": {
            "nstages": nstages,
            "mole_rr": _parse_f(m_rr.group(1)) if m_rr else None,
            "distillate_flow": _parse_f(m_d.group(1)) if m_d else None,
            "condenser_duty": _parse_f(m_qc.group(1)) if m_qc else None,
            "reboiler_duty": _parse_f(m_qr.group(1)) if m_qr else None,
        },
        "stage_profiles": profiles,
        "diagnostic": {
            "health_score": max(0, score),
            "dead_zones": dead_zones,
            "temp_inversions": temp_inversions,
            "issues": issues,
            "recommendations": recommendations,
        },
    }


def _standalone_vlle_diag(rep_path: Path, block: str | None = None) -> dict[str, Any]:
    text = rep_path.read_text(encoding="latin-1", errors="ignore")
    has_l2 = bool(re.search(r"LIQUID\s*2|L2-COMPS|DECANTER|TWO LIQUID|FREE-WATER", text, re.I))
    stages = _parse_radfrac_stage_profiles(text)
    l2_mentions = re.findall(r"STAGE\s+(\d+).*?(?:LIQUID\s*2|TWO\s+LIQUID|DECANTER)", text, re.I)
    return {
        "source": "standalone_cleanroom_full",
        "rep_path": str(rep_path),
        "block": block or "AUTO",
        "two_liquid_phase_detected": has_l2,
        "l2_active_stages_mentioned": sorted({int(x) for x in l2_mentions}),
        "stages": stages,
        "engineering_notes": [
            "Ensure NRTL or UNIQUAC with verified VLLE/LLE binary parameters (never WILSON).",
            "For internal decanters, verify organic reflux vs aqueous water-draw split.",
        ],
    }


def _standalone_hydraulics_diag(rep_path: Path, block: str | None = None) -> dict[str, Any]:
    text = rep_path.read_text(encoding="latin-1", errors="ignore")
    m_diam = re.search(r"(?:SECTION\s+)?DIAMETER\s+(" + _FLOAT_RE + r")", text, re.I)
    m_ts = re.search(r"TRAY\s+SPACING\s+(" + _FLOAT_RE + r")", text, re.I)
    m_flood = re.search(r"(?:MAXIMUM\s+)?(?:PERCENT\s+)?FLOOD(?:ING)?\s*[:=]?\s*(" + _FLOAT_RE + r")", text, re.I)
    diam_m = _parse_f(m_diam.group(1)) if m_diam else 1.0
    ts_m = _parse_f(m_ts.group(1)) if m_ts else 0.6096
    flood_pct = _parse_f(m_flood.group(1)) if m_flood else None
    if diam_m > 20.0:  # likely mm or ft
        diam_m = diam_m / 1000.0 if diam_m > 100.0 else diam_m * 0.3048
    if ts_m > 5.0:
        ts_m = ts_m / 1000.0 if ts_m > 50.0 else ts_m * 0.3048

    env = compute_tray_operating_envelope(
        diameter_m=diam_m,
        tray_spacing_m=ts_m,
        op_qv_m3_s=(0.45 * math.pi * (diam_m ** 2) / 4.0) * (flood_pct / 80.0 if flood_pct else 0.75),
        op_ql_m3_s=0.004 * (diam_m ** 2),
    )
    return {
        "source": "standalone_cleanroom_bennett83_fair61",
        "rep_path": str(rep_path),
        "block": block or "AUTO",
        "reported_flood_pct": flood_pct,
        "hydraulics_envelope": env,
        "ascii_diagram": env["ascii_diagram"],
        "status": "WARN" if (flood_pct is not None and flood_pct > 80.0) else "OK",
    }


def _standalone_ratesep_diag(rep_path: Path, block: str | None = None) -> dict[str, Any]:
    text = rep_path.read_text(encoding="latin-1", errors="ignore")
    blocks = sorted(set(re.findall(r"BLOCK:\s+([A-Z0-9_-]+)\s+MODEL:\s+RADFRAC", text, re.I)))
    has_rs = bool(re.search(r"RATE-BASED|RATESEP|MASS TRANSFER|INTERFACIAL AREA|FILM", text, re.I))
    m_corr = re.findall(r"\b(ONDA-68|BRF-85|BRF-92|BILLET-93|CHAN-FAIR|SCHEFFE-87|CHILTON-COLBURN)\b", text, re.I)
    profiles = _parse_radfrac_stage_profiles(text)
    # Provide a sample Onda-68 reference benchmark calculation for sanity-checking reported k_L/k_G/a_e
    onda_ref = onda_1968_mass_transfer(
        u_l_m_s=0.005, u_g_m_s=0.8,
        rho_l=990.0, mu_l=0.001, d_l=1.8e-9, sigma_l=0.068,
        rho_g=1.2, mu_g=1.8e-5, d_g=1.6e-5,
    )
    return {
        "source": "standalone_cleanroom_ratesep",
        "rep_path": str(rep_path),
        "block": block or (blocks[0] if blocks else "AUTO"),
        "blocks": blocks,
        "rate_based_detected": has_rs,
        "detected_correlations": sorted({c.upper() for c in m_corr}),
        "stage_profiles_count": len(profiles),
        "onda68_reference_check": onda_ref,
        "available_cleanroom_calculators": ["onda_1968_mass_transfer", "chilton_colburn_ht_coeff"],
    }


class DistillationDiagnostics:
    """Full Clean-Room published-literature column diagnostics with optional external KB plugin."""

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
