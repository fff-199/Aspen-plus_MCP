"""Independent Mass, Element/Atom (reactive-safe!), and Energy conservation verifier."""
from __future__ import annotations

from collections import defaultdict
import re
from typing import Any

from ..catalog.handbook import PUBLIC_SPECIES_HANDBOOK

# Common Aspen component IDs / trivial names -> empirical chemical formula (150+ public species auto-merged)
COMMON_FORMULAS: dict[str, str] = {
    k: str(v["alias"])
    for k, v in PUBLIC_SPECIES_HANDBOOK.items()
    if v.get("alias")
}
COMMON_FORMULAS.update({
    "WATER": "H2O",
    "H2O": "H2O",
    "BENZENE": "C6H6",
    "BENZ": "C6H6",
    "TOLUENE": "C7H8",
    "TOL": "C7H8",
    "METHANE": "CH4",
    "ETHANE": "C2H6",
    "PROPANE": "C3H8",
    "BUTANE": "C4H10",
    "HYDROGEN": "H2",
    "NITROGEN": "N2",
    "OXYGEN": "O2",
    "THF": "C4H8O",
    "TETRAHYDROFURAN": "C4H8O",
    "METHANOL": "CH4O",
    "MEOH": "CH4O",
    "ETHANOL": "C2H6O",
    "ETOH": "C2H6O",
    "ACETIC-ACID": "C2H4O2",
    "HAC": "C2H4O2",
    "MEA": "C2H7NO",
    "MDEA": "C5H13NO2",
    "NMP": "C5H9NO",
    "CUMENE": "C9H12",
    "BIPHENYL": "C12H10",
    "DIPHENYL": "C12H10",
    "AMMONIA": "NH3",
    "CYCLOHEXANE": "C6H12",
    "ETHYLENE": "C2H4",
    "PROPYLENE": "C3H6",
    "STYRENE": "C8H8",
    "ACETONE": "C3H6O",
    "CARBON-MONOXIDE": "CO",
    "CARBON-DIOXIDE": "CO2",
    "HYDROGEN-SULFIDE": "H2S",
    "NITRIC-ACID": "HNO3",
    "SULFURIC-ACID": "H2SO4",
    "HYDROCHLORIC-ACID": "HCl",
    "SODIUM-CHLORIDE": "NaCl",
    "SODIUM-HYDROXIDE": "NaOH",
    "IRON-OXIDE": "Fe3O4",
    "FE3O4": "Fe3O4",
    "FE2O3": "Fe2O3",
    "FE+3": "Fe",
    "FE+2": "Fe",
    "NA+": "Na",
    "K+": "K",
    "CA+2": "Ca",
    "CA++": "Ca",
    "CL-": "Cl",
    "OH-": "OH",
    "H+": "H",
    "H3O+": "H3O",
    "NO3-": "NO3",
    "SO4--": "SO4",
    "SO4-2": "SO4",
    "HCO3-": "HCO3",
    "CO3--": "CO3",
    "CO3-2": "CO3",
    "NH4+": "NH4",
})

_TWO_LETTER_UPPER_ELEMENTS = {
    "FE": "Fe",
    "NA": "Na",
    "CL": "Cl",
    "CA": "Ca",
    "MG": "Mg",
    "AL": "Al",
    "SI": "Si",
    "CU": "Cu",
    "ZN": "Zn",
    "NI": "Ni",
    "MN": "Mn",
    "CR": "Cr",
    "CO": "Co",  # careful: CO is Carbon Monoxide unless explicitly Cobalt
    "LI": "Li",
    "BA": "Ba",
    "BR": "Br",
    "TI": "Ti",
    "AG": "Ag",
    "AU": "Au",
    "PB": "Pb",
    "HG": "Hg",
    "PT": "Pt",
    "PD": "Pd",
}

_VALID_ELEMENTS = {
    "H", "He", "Li", "Be", "B", "C", "N", "O", "F", "Ne",
    "Na", "Mg", "Al", "Si", "P", "S", "Cl", "Ar", "K", "Ca",
    "Ti", "V", "Cr", "Mn", "Fe", "Co", "Ni", "Cu", "Zn", "Br",
    "Ag", "Sn", "I", "Ba", "Pt", "Au", "Hg", "Pb",
}


def _normalize_formula_case(raw: str) -> str:
    """Convert all-uppercase Aspen formulas (e.g. NACL, FE3O4, HNO3, C4H8O) to IUPAC case."""
    s = raw.strip()
    # Strip trailing ionic charge like +3, -2, ++, --, +, -
    s = re.sub(r"[+-]\d*$|[+-]+$", "", s)
    if not s:
        return ""
    if s.isupper():
        # Preserve CO / CO2 as C + O rather than Cobalt
        if s in ("CO", "CO2", "COS"):
            return s
        # Replace known 2-letter uppercase metals/halogens safely
        for up, iupac in sorted(_TWO_LETTER_UPPER_ELEMENTS.items(), key=lambda kv: -len(kv[0])):
            if up == "CO":
                continue
            s = s.replace(up, iupac)
    return s


def parse_chemical_formula(
    cid_or_formula: str,
    formula_map: dict[str, str] | None = None,
) -> dict[str, float] | None:
    """Parse an Aspen component ID or chemical formula into element counts {element: count}."""
    key = cid_or_formula.strip()
    key_up = key.upper()

    if formula_map:
        if key in formula_map:
            key = formula_map[key]
        elif key_up in {k.upper(): v for k, v in formula_map.items()}:
            key = {k.upper(): v for k, v in formula_map.items()}[key_up]
        key_up = key.upper()

    if key_up in COMMON_FORMULAS:
        formula = COMMON_FORMULAS[key_up]
    else:
        formula = _normalize_formula_case(key)

    if not formula:
        return None

    # Tokenize nested parentheses & element symbols
    tokens = re.findall(r"([A-Z][a-z]?|\(|\)|\d+(?:\.\d+)?)", formula)
    if "".join(tokens) != formula:
        return None

    stack: list[dict[str, float]] = [defaultdict(float)]
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "(":
            stack.append(defaultdict(float))
            i += 1
        elif tok == ")":
            if len(stack) == 1:
                return None
            group = stack.pop()
            mult = 1.0
            if i + 1 < len(tokens) and re.fullmatch(r"\d+(?:\.\d+)?", tokens[i + 1]):
                mult = float(tokens[i + 1])
                i += 2
            else:
                i += 1
            for el, cnt in group.items():
                stack[-1][el] += cnt * mult
        elif re.fullmatch(r"[A-Z][a-z]?", tok):
            if tok not in _VALID_ELEMENTS:
                return None
            cnt = 1.0
            if i + 1 < len(tokens) and re.fullmatch(r"\d+(?:\.\d+)?", tokens[i + 1]):
                cnt = float(tokens[i + 1])
                i += 2
            else:
                i += 1
            stack[-1][tok] += cnt
        else:
            return None

    if len(stack) != 1 or not stack[0]:
        return None
    return dict(stack[0])


def _rel_err_pct(v_in: float, v_out: float) -> float:
    denom = max(abs(v_in), abs(v_out), 1e-12)
    return abs(v_out - v_in) / denom * 100.0


def verify_balances(
    inlet_or_streams: dict[str, Any],
    outlet_or_feeds: dict[str, Any] | list[str],
    product_streams: list[str] | None = None,
    *,
    block_duties: dict[str, float] | None = None,
    formula_map: dict[str, str] | None = None,
    mass_tol_pct: float = 0.1,
    atom_tol_pct: float = 0.5,
    energy_tol_pct: float = 2.0,
) -> dict[str, Any]:
    """Verify total Mass, Element/Atom (reactive-safe), and Energy conservation.

    Accepts either:
      - verify_balances(inlet_streams_dict, outlet_streams_dict, ...)
      - verify_balances(all_streams_dict, feed_names_list, product_names_list, ...)
    """
    if isinstance(outlet_or_feeds, list):
        all_streams = inlet_or_streams.get("streams", inlet_or_streams)
        inlet_streams = {k: all_streams[k] for k in outlet_or_feeds if k in all_streams}
        outlet_streams = {k: all_streams[k] for k in (product_streams or []) if k in all_streams}
    else:
        inlet_streams = inlet_or_streams
        outlet_streams = outlet_or_feeds

    # 1. Total Mass Balance (+ informational total mole delta)
    mass_in = sum(float(s.get("mass_flow") or 0.0) for s in inlet_streams.values())
    mass_out = sum(float(s.get("mass_flow") or 0.0) for s in outlet_streams.values())
    mole_in = sum(float(s.get("mole_flow") or 0.0) for s in inlet_streams.values())
    mole_out = sum(float(s.get("mole_flow") or 0.0) for s in outlet_streams.values())
    has_mass = (mass_in > 0.0) or (mass_out > 0.0)
    mass_err_pct = _rel_err_pct(mass_in, mass_out) if has_mass else 0.0
    mass_ok = (not has_mass) or (mass_err_pct <= mass_tol_pct)

    # 2. Element / Atom Balance across all substreams
    atoms_in: dict[str, float] = defaultdict(float)
    atoms_out: dict[str, float] = defaultdict(float)
    unparsed: set[str] = set()

    def _accum_atoms(streams_map: dict[str, dict[str, Any]], target: dict[str, float]) -> None:
        for sdata in streams_map.values():
            substreams = sdata.get("substreams") or {}
            for sub_data in substreams.values():
                mflow = sub_data.get("mole_flow") or {}
                for cid, n_val in mflow.items():
                    nv = float(n_val or 0.0)
                    if abs(nv) < 1e-15:
                        continue
                    parsed = parse_chemical_formula(cid, formula_map=formula_map)
                    if parsed is None:
                        unparsed.add(cid)
                        continue
                    for el, coeff in parsed.items():
                        target[el] += nv * coeff

    _accum_atoms(inlet_streams, atoms_in)
    _accum_atoms(outlet_streams, atoms_out)

    all_elements = sorted(set(atoms_in.keys()) | set(atoms_out.keys()))
    atom_details: dict[str, dict[str, Any]] = {}
    atom_all_ok = True
    for el in all_elements:
        vi = atoms_in.get(el, 0.0)
        vo = atoms_out.get(el, 0.0)
        err = _rel_err_pct(vi, vo)
        ok = err <= atom_tol_pct
        if not ok:
            atom_all_ok = False
        atom_details[el] = {
            "in": round(vi, 6),
            "out": round(vo, 6),
            "abs_diff": round(vo - vi, 6),
            "rel_error_pct": round(err, 4),
            "passed": ok,
        }

    # 3. Energy Balance (H_in + sum(Q_blocks) == H_out)
    h_in_vals = [s.get("enthalpy_flow") for s in inlet_streams.values() if s.get("enthalpy_flow") is not None]
    h_out_vals = [s.get("enthalpy_flow") for s in outlet_streams.values() if s.get("enthalpy_flow") is not None]
    energy_section: dict[str, Any]
    energy_ok = True
    if h_in_vals and h_out_vals and len(h_in_vals) == len(inlet_streams) and len(h_out_vals) == len(outlet_streams):
        h_in = sum(float(x) for x in h_in_vals)
        h_out = sum(float(x) for x in h_out_vals)
        q_net = sum(float(v) for v in (block_duties or {}).values())
        e_lhs = h_in + q_net
        e_err_pct = _rel_err_pct(e_lhs, h_out)
        energy_ok = e_err_pct <= energy_tol_pct
        energy_section = {
            "evaluated": True,
            "H_in": round(h_in, 4),
            "Q_blocks_net": round(q_net, 4),
            "H_in_plus_Q": round(e_lhs, 4),
            "H_out": round(h_out, 4),
            "rel_error_pct": round(e_err_pct, 4),
            "tolerance_pct": energy_tol_pct,
            "passed": energy_ok,
        }
    else:
        energy_section = {
            "evaluated": False,
            "reason": "Stream HMX_FLOW not available on all boundary streams; skipped energy closure.",
            "passed": True,
        }

    if not mass_ok or not atom_all_ok or not energy_ok:
        verdict = "FAIL"
    elif unparsed:
        verdict = "WARN"
    else:
        verdict = "PASS"

    return {
        "status": verdict,
        "verdict": verdict,
        "inlet_streams": list(inlet_streams.keys()),
        "outlet_streams": list(outlet_streams.keys()),
        "mass_balance": {
            "evaluated": has_mass,
            "mass_in": round(mass_in, 6),
            "mass_out": round(mass_out, 6),
            "abs_diff": round(mass_out - mass_in, 6),
            "rel_err_pct": round(mass_err_pct, 4),
            "rel_error_pct": round(mass_err_pct, 4),
            "tolerance_pct": mass_tol_pct,
            "passed": mass_ok,
        },
        "atom_balance": {
            "evaluated": len(all_elements) > 0,
            "elements": atom_details,
            "unparsed_components": sorted(unparsed),
            "tolerance_pct": atom_tol_pct,
            "passed": atom_all_ok,
        },
        "mole_balance_info_only": {
            "in": round(mole_in, 6),
            "out": round(mole_out, 6),
            "delta": round(mole_out - mole_in, 6),
            "note": "Informational only: reactions do not conserve total moles (Dead-End #8).",
        },
        "energy_balance": energy_section,
    }
