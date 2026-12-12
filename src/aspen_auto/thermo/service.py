"""Standalone Clean-Room thermodynamic property method selector and explainer (with optional KB plugin)."""
from __future__ import annotations

import re
from typing import Any

from ..bridge import OptionalKBBridge
from ..catalog.service import BUILTIN_COMPONENTS
from ..config import AspenAutoConfig, get_config

# Published chemical engineering thermodynamic method profiles (Carlson 1996 / Seider-Seader-Lewin)
BUILTIN_METHOD_PROFILES: dict[str, dict[str, Any]] = {
    "NRTL": {
        "archetype": "activity_coeff_ig",
        "vapor_model": "Ideal Gas",
        "liquid_model": "NRTL (Renon-Prausnitz)",
        "primary_binary_param": "NRTL",
        "best_for": "Low-pressure (< 2-5 bar) polar non-ideal mixtures, azeotropes, VLE & LLE/VLLE.",
        "silent_risks": ["Missing NRTL BIPs silently degrade to ideal solution (gamma = 1), making azeotropes vanish."],
    },
    "NRTL-RK": {
        "archetype": "activity_coeff_rk",
        "vapor_model": "Redlich-Kwong EOS",
        "liquid_model": "NRTL",
        "primary_binary_param": "NRTL",
        "best_for": "Moderate-pressure (up to ~10-15 bar) polar non-ideal mixtures, azeotropes, and LLE/VLLE.",
        "silent_risks": ["Missing NRTL BIPs silently degrade to gamma = 1."],
    },
    "NRTL-HOC": {
        "archetype": "activity_coeff_hoc",
        "vapor_model": "Hayden-O'Connell (vapor-phase dimerization)",
        "liquid_model": "NRTL",
        "primary_binary_param": "NRTL",
        "best_for": "Systems containing associating carboxylic acids (acetic acid, formic acid) with vapor dimerization.",
        "silent_risks": ["Omitting HOC for acetic/formic acid distorts vapor-liquid equilibrium severely."],
    },
    "UNIQUAC": {
        "archetype": "activity_coeff_ig",
        "vapor_model": "Ideal Gas",
        "liquid_model": "UNIQUAC",
        "primary_binary_param": "UNIQ",
        "best_for": "Polar non-ideal VLE and LLE/VLLE systems, especially large-size-difference molecules.",
        "silent_risks": ["Missing UNIQ BIPs silently degrade to combinatorial-only / ideal behavior."],
    },
    "WILSON": {
        "archetype": "activity_coeff_ig",
        "vapor_model": "Ideal Gas",
        "liquid_model": "Wilson",
        "primary_binary_param": "WILSON",
        "best_for": "Single-liquid-phase polar VLE only. NEVER use for LLE / VLLE / decanters.",
        "silent_risks": ["Mathematically incapable of predicting two liquid phases (Dead-End #10)."],
    },
    "PENG-ROB": {
        "archetype": "cubic_eos",
        "vapor_model": "Peng-Robinson EOS",
        "liquid_model": "Peng-Robinson EOS",
        "primary_binary_param": "PRKBV",
        "best_for": "Hydrocarbons, gas processing, high-pressure / supercritical mixtures, refinery light ends.",
        "silent_risks": ["Missing pure-component Tc/Pc silently fall back to dummy critical constants; poor for strong polar/electrolytes."],
    },
    "RK-SOAVE": {
        "archetype": "cubic_eos",
        "vapor_model": "Soave-Redlich-Kwong EOS",
        "liquid_model": "Soave-Redlich-Kwong EOS",
        "primary_binary_param": "RKSKBV",
        "best_for": "Hydrocarbons, synthesis gas, hydrogen-rich high-pressure processes.",
        "silent_risks": ["Poor accuracy for polar/aqueous non-ideal liquid mixtures."],
    },
    "ELECNRTL": {
        "archetype": "electrolyte_nrtl",
        "vapor_model": "Redlich-Kwong EOS",
        "liquid_model": "Electrolyte NRTL (PDH + Born + local composition)",
        "primary_binary_param": "GMELCC",
        "best_for": "General aqueous strong/weak electrolytes, salts, acids/bases, salting-out, precipitation.",
        "silent_risks": ["Requires CHEMISTRY block and TRUE-COMPS=YES for accurate ionic speciation and pH."],
    },
    "ENRTL-RK": {
        "archetype": "electrolyte_nrtl_rk",
        "vapor_model": "Redlich-Kwong EOS",
        "liquid_model": "Unsymmetric Electrolyte NRTL",
        "primary_binary_param": "GMENCC",
        "best_for": "Amine / acid-gas capture (MEA/MDEA/NH3 + CO2/H2S) when backed by ACIDGAS databank or explicit GMENCC.",
        "silent_risks": ["Without ACIDGAS or explicit GMENCC pairs, silently collapses to PDH-only (salting-out disappears)."],
    },
    "PITZER": {
        "archetype": "electrolyte_pitzer",
        "vapor_model": "Redlich-Kwong EOS",
        "liquid_model": "Pitzer virial electrolyte activity model",
        "primary_binary_param": "GMPTB0",
        "best_for": "High-ionic-strength brines and multi-salt aqueous solubility/co-precipitation.",
        "silent_risks": ["Ternary psi_ijk (GMPTPS) must be entered via COM InsertRow(0,0), not .inp BPVAL/PPVAL."],
    },
    "STEAMNBS": {
        "archetype": "steam_table",
        "vapor_model": "NBS/NRC Steam Tables",
        "liquid_model": "NBS/NRC Steam Tables",
        "primary_binary_param": None,
        "best_for": "Pure water / steam power cycles and utility headers.",
        "silent_risks": ["Pure H2O only; do not use for multi-component mixtures."],
    },
    "IDEAL": {
        "archetype": "ideal",
        "vapor_model": "Ideal Gas",
        "liquid_model": "Raoult's Law (gamma = 1)",
        "primary_binary_param": None,
        "best_for": "Near-ideal low-pressure mixtures (e.g., close-boiling hydrocarbon isomers) and quick initial estimates.",
        "silent_risks": ["Cannot predict azeotropes, liquid-liquid immiscibility, or high-pressure fugacity effects."],
    },
    "UNIF-DMD": {
        "archetype": "predictive_group_contrib",
        "vapor_model": "Ideal Gas / RK",
        "liquid_model": "Modified UNIFAC (Dortmund)",
        "primary_binary_param": None,
        "best_for": "Predictive VLE/LLE screening when experimental NRTL/UNIQUAC binary parameters are unavailable.",
        "silent_risks": ["Requires functional group definitions (UFGRPD) for every component."],
    },
}


class ThermoService:
    """Standalone thermodynamic method selector & explainer with optional external KB augmentation."""

    def __init__(
        self,
        config: AspenAutoConfig | None = None,
        bridge: OptionalKBBridge | None = None,
    ) -> None:
        self.config = config or get_config()
        self.bridge = bridge or OptionalKBBridge(self.config)

    def explain_method(self, opset: str) -> dict[str, Any]:
        op = opset.strip().upper()

        # Optional deep 4-layer explanation from user's external KB if configured
        m65 = self.bridge.load_optional_script("prop_selector_65", "65_prop_method_selector.py")
        pdb = self.bridge.load_optional_script("prop_db_client", "prop_db_client.py")
        if m65 is not None and pdb is not None:
            try:
                store = pdb.AnatomyStore()
                raw = m65.explain_opset(store, op)
                return {
                    "source": "external_kb_plugin",
                    "option_set": raw.get("optionSet"),
                    "uses_henry": raw.get("usesHenry"),
                    "uses_unifac_predictive": raw.get("usesUnifacPredictive"),
                    "core_equilibrium_models": raw.get("coreEquilibriumModels", []),
                    "models_count": len(raw.get("coreEquilibriumModels", [])),
                    "silent_risks": raw.get("silentRisks", []),
                    "raw_summary_text": m65.format_explain_text(raw),
                }
            except Exception:
                pass

        info = BUILTIN_METHOD_PROFILES.get(op)
        if info is None:
            return {
                "source": "builtin_cleanroom",
                "option_set": op,
                "found": False,
                "known_methods": sorted(BUILTIN_METHOD_PROFILES.keys()),
                "raw_summary_text": f"OptionSet '{op}' is not in the built-in summary catalog. Known core methods: {', '.join(sorted(BUILTIN_METHOD_PROFILES))}",
            }
        return {
            "source": "builtin_cleanroom",
            "option_set": op,
            "found": True,
            "models_count": 2,
            **info,
            "raw_summary_text": f"{op} ({info['archetype']}): Vapor={info['vapor_model']}, Liquid={info['liquid_model']}. Best for: {info['best_for']}",
        }

    def select_method(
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
        comps = [c.strip().upper() for c in components if c and c.strip()]
        if not comps:
            raise ValueError("components must contain at least one species name/ID.")

        # Optional external KB selector if explicitly configured
        m65 = self.bridge.load_optional_script("prop_selector_65", "65_prop_method_selector.py")
        pdb = self.bridge.load_optional_script("prop_db_client", "prop_db_client.py")
        if m65 is not None and pdb is not None:
            try:
                store = pdb.AnatomyStore()
                snap = pdb.LocalDbClient.query_snapshot(comps, dbs=pdb.ALL_SQL_DBS, decrypt_pure=True, decrypt_binary=False)
                t_max = float(temp_max_c) if temp_max_c is not None else float(temp_c)
                cp = m65.profile_components(comps, snap, float(temp_c), t_max, float(pres_bar), process, phases)
                ranked = m65.score_option_sets(store, comps, cp, snap, nonideal=nonideal)[: max(1, top_n)]
                starter = m65.build_starter_inp(ranked[0], cp) if ranked else ""
                return {
                    "source": "external_kb_plugin",
                    "query": {"components": comps, "T_min_C": temp_c, "T_max_C": t_max, "P_bar": pres_bar, "process": process, "phases": phases},
                    "recommended_methods": [
                        {
                            "rank": i,
                            "option_set": c.get("optionSet"),
                            "score": c.get("score"),
                            "archetype": c.get("archetype"),
                            "reasons": c.get("reasons", []),
                            "warnings": c.get("warnings", []),
                        }
                        for i, c in enumerate(ranked, 1)
                    ],
                    "starter_inp": starter,
                    "human_confirmation_required": True,
                }
            except Exception:
                pass

        # Standalone Clean-Room chemical engineering decision tree
        proc = process.strip().lower()
        ph = phases.strip().upper()
        has_ions = any(bool(re.search(r"[+-]\d*$", c)) or (BUILTIN_COMPONENTS.get(c, {}).get("is_ion")) for c in comps)
        has_water = any(c in ("H2O", "WATER") for c in comps)
        has_acid = any(c in ("ACETIC-ACID", "FORMIC-ACID", "HAC") or BUILTIN_COMPONENTS.get(c, {}).get("associating_acid") for c in comps)
        has_amine = any(c in ("MEA", "MDEA", "DEA", "PZ") or BUILTIN_COMPONENTS.get(c, {}).get("amine") for c in comps) or proc in ("amine", "acidgas")
        has_acid_gas = any(c in ("CO2", "H2S", "SO2") for c in comps)
        all_hc = all(
            c in ("CH4", "METHANE", "C2H6", "ETHANE", "C3H8", "PROPANE", "C4H10", "BENZENE", "TOLUENE", "H2", "CO", "N2")
            or BUILTIN_COMPONENTS.get(c, {}).get("hydrocarbon")
            for c in comps
        )
        is_lle = ph in ("LLE", "VLLE") or proc in ("lle", "vlle", "extraction", "decanter")

        candidates: list[dict[str, Any]] = []
        if len(comps) == 1 and has_water:
            candidates = [
                {"option_set": "STEAMNBS", "score": 98.0, "reasons": ["Pure water/steam system: NBS/NRC steam tables give exact properties."], "warnings": []},
                {"option_set": "PENG-ROB", "score": 65.0, "reasons": ["General cubic EOS fallback."], "warnings": ["Less accurate than STEAMNBS for pure water."]},
            ]
        elif has_amine and has_acid_gas:
            candidates = [
                {"option_set": "ENRTL-RK", "score": 95.0, "reasons": ["Standard amine / acid-gas reactive absorption model (pair with ACIDGAS databank)."], "warnings": ["Requires ACIDGAS databank or explicit GMENCC pairs to avoid PDH-only collapse."]},
                {"option_set": "ELECNRTL", "score": 90.0, "reasons": ["Robust general aqueous electrolyte NRTL model with CHEMISTRY + TRUE-COMPS=YES."], "warnings": []},
            ]
        elif has_ions or proc in ("electrolyte", "salt", "brine", "precipitation"):
            candidates = [
                {"option_set": "ELECNRTL", "score": 96.0, "reasons": ["Preferred default for aqueous strong/weak electrolytes, salts, acids, and salting-out."], "warnings": ["Define CHEMISTRY and TRUE-COMPS=YES."]},
                {"option_set": "PITZER", "score": 88.0, "reasons": ["High accuracy for concentrated brines and multi-salt co-precipitation."], "warnings": ["Ternary GMPTPS must be inserted via COM InsertRow(0,0)."]},
                {"option_set": "ENRTL-RK", "score": 80.0, "reasons": ["Alternative unsymmetric eNRTL with RK vapor phase."], "warnings": ["Verify GMENCC binary pair coverage before running."]},
            ]
        elif has_acid:
            candidates = [
                {"option_set": "NRTL-HOC", "score": 96.0, "reasons": ["Hayden-O'Connell vapor model captures carboxylic acid dimerization."], "warnings": ["Verify NRTL binary parameters are active (not zeroed by NOASPENPCD)."]},
                {"option_set": "UNIQUAC", "score": 82.0, "reasons": ["Strong liquid non-ideality model (pair with HOC vapor phase if dimerization matters)."], "warnings": ["Use UNIQ-HOC for vapor-phase dimerization."]},
                {"option_set": "NRTL-RK", "score": 74.0, "reasons": ["Moderate pressure fallback without vapor dimerization."], "warnings": ["Underpredicts vapor-phase association of carboxylic acids."]},
            ]
        elif all_hc or pres_bar >= 15.0 or proc in ("oil", "gas", "refinery", "high_pressure", "syngas"):
            candidates = [
                {"option_set": "PENG-ROB", "score": 95.0, "reasons": ["Industry standard cubic EOS for hydrocarbons, syngas, and high-pressure systems (> 10-15 bar)."], "warnings": ["Verify pure Tc/Pc and binary PRKBV for non-hydrocarbon polar pairs."]},
                {"option_set": "RK-SOAVE", "score": 92.0, "reasons": ["Well-established cubic EOS for light hydrocarbons and hydrogen-rich gas processing."], "warnings": []},
                {"option_set": "NRTL-RK", "score": 70.0, "reasons": ["Consider if significant polar/aqueous liquid phase is present below 15 bar."], "warnings": []},
            ]
        else:
            # Polar non-ideal / azeotropic / LLE / general chemical mixtures
            candidates = [
                {"option_set": "NRTL-RK", "score": 94.0 if pres_bar > 2.0 else 91.0, "reasons": ["Handles polar non-ideal VLE, azeotropes, and LLE/VLLE up to ~10-15 bar."], "warnings": ["Ensure NRTL binary parameters are present; NOASPENPCD cold load without BPVAL collapses to gamma=1."]},
                {"option_set": "NRTL", "score": 93.0 if pres_bar <= 2.0 else 86.0, "reasons": ["Standard low-pressure polar activity-coefficient model for VLE/LLE/VLLE."], "warnings": ["Verify NRTL BIP availability."]},
                {"option_set": "UNIQUAC", "score": 89.0, "reasons": ["Strong alternative for polar mixtures and liquid-liquid extraction (LLE/VLLE)."], "warnings": ["Verify UNIQ BIP availability."]},
                {"option_set": "UNIF-DMD", "score": 80.0, "reasons": ["Predictive modified UNIFAC (Dortmund) when experimental BIPs are missing."], "warnings": ["Validate against experimental VLE/azeotrope data when available."]},
            ]
            if not is_lle and not nonideal and proc not in ("azeotrope",):
                candidates.append(
                    {"option_set": "IDEAL", "score": 65.0, "reasons": ["Fast baseline for near-ideal low-pressure screening."], "warnings": ["Cannot capture azeotropes or non-ideal liquid activity."]}
                )

        ranked = sorted(candidates, key=lambda x: -x["score"])[: max(1, top_n)]
        for i, item in enumerate(ranked, 1):
            item["rank"] = i
            prof = BUILTIN_METHOD_PROFILES.get(item["option_set"], {})
            item["archetype"] = prof.get("archetype", "custom")

        top_op = ranked[0]["option_set"]
        db = self.config.default_databank
        comp_lines = "\n".join(
            f"    {c[:8]} {BUILTIN_COMPONENTS.get(c, {}).get('name', c)}" for c in comps
        )
        starter_inp = (
            f"DYNAMICS RESULTS=ON\n"
            f"IN-UNITS MET PRESSURE=bar TEMPERATURE=C\n"
            f"DEF-STREAMS CONVEN ALL\n"
            f"DATABANKS '{db}'\n"
            f"PROP-SOURCES '{db}'\n"
            f"COMPONENTS\n{comp_lines}\n"
            f"PROPERTIES {top_op}\n"
        )

        return {
            "source": "builtin_cleanroom",
            "query": {"components": comps, "T_min_C": temp_c, "T_max_C": temp_max_c or temp_c, "P_bar": pres_bar, "process": process, "phases": phases},
            "recommended_methods": ranked,
            "starter_inp": starter_inp,
            "human_confirmation_required": True,
            "confirmation_prompt": "Confirm the selected property method and binary parameter strategy before committing full plant simulation.",
        }

    def decrypt_bips(
        self,
        components: list[str],
        opset: str,
        *,
        phases: str = "AUTO",
        noaspenpcd: bool = True,
    ) -> dict[str, Any]:
        """Audit pairwise BIP requirements; delegates to optional local KB provider if configured."""
        m66 = self.bridge.load_optional_script("prop_auditor_66", "66_prop_bip_auditor.py")
        pdb = self.bridge.load_optional_script("prop_db_client", "prop_db_client.py")
        comps = [c.strip().upper() for c in components if c and c.strip()]
        if len(comps) < 2:
            raise ValueError("Provide at least 2 components.")

        if m66 is not None and pdb is not None:
            try:
                store = pdb.AnatomyStore()
                spec = {
                    "sourceType": "api", "file": "(api)", "relPath": f"API:{opset}",
                    "optionSet": opset.strip().upper(), "routeOverrides": {}, "modelOverrides": [],
                    "databanks": [self.config.default_databank], "noaspenpcd": noaspenpcd,
                    "freeWaterSetting": None,
                    "components": [{"cid": c, "dbname": c, "aname": c, "type": "CONVENTIONAL", "query": c} for c in comps],
                    "henryCids": [], "binaryBlocks": [], "explicitBpvals": [],
                    "hasUserPurePropdata": False, "hasLleOrVlleBlocks": phases.upper() in ("LLE", "VLLE"),
                }
                queries = m66._collect_all_queries_from_specs([spec])
                snap = pdb.LocalDbClient.query_snapshot(queries, dbs=pdb.ALL_SQL_DBS, decrypt_pure=True, decrypt_binary=False)
                audit = m66.audit_simulation_spec(store, spec, snap, phases_override=None if phases.upper() == "AUTO" else phases.upper())
                patch_text = m66.generate_patch_for_audit(audit) or ""
                return {"source": "external_kb_plugin", "option_set": opset.upper(), "status": audit.get("status"), "findings": audit.get("findings", []), "patch_text": patch_text.strip()}
            except Exception:
                pass

        # Clean-Room standalone advisory: recommend removing NOASPENPCD (so Aspen loads its own licensed databank)
        # or adding explicit UNIFAC estimation / user-supplied BPVALs.
        op = opset.strip().upper()
        pairs = [(comps[i], comps[j]) for i in range(len(comps)) for j in range(i + 1, len(comps))]
        is_gamma = any(k in op for k in ("NRTL", "UNIQ", "WILSON"))
        est_lines = [f"ESTIMATE\n    {('UNIQ' if 'UNIQ' in op else 'NRTL')} {a} {b} UNIFAC" for a, b in pairs] if is_gamma else []
        return {
            "source": "builtin_cleanroom",
            "option_set": op,
            "status": "WARN" if (noaspenpcd and is_gamma) else "PASS",
            "pairs": [list(p) for p in pairs],
            "guidance": (
                "In standalone mode, remove `/ NOASPENPCD` from DATABANKS so Aspen Plus loads its own licensed binary databanks "
                "on import, OR supply explicit `PROP-DATA` `BPVAL` / `ESTIMATE ... UNIFAC` lines."
            ),
            "patch_text": "\n".join(est_lines),
        }
