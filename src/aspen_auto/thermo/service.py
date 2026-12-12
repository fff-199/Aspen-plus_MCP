"""Standalone Clean-Room thermodynamic method selector & explainer (51 OptionSets + optional KB plugin)."""
from __future__ import annotations

import re
from typing import Any

from ..bridge import OptionalKBBridge
from ..catalog.handbook import PUBLIC_SPECIES_HANDBOOK
from ..config import AspenAutoConfig, get_config
from .catalog import BUILTIN_METHOD_COUNT, BUILTIN_METHOD_PROFILES


class ThermoService:
    """Standalone thermodynamic method selector & explainer covering 51 major OptionSets."""

    def __init__(
        self,
        config: AspenAutoConfig | None = None,
        bridge: OptionalKBBridge | None = None,
    ) -> None:
        self.config = config or get_config()
        self.bridge = bridge or OptionalKBBridge(self.config)

    def explain_method(self, opset: str) -> dict[str, Any]:
        op = opset.strip().upper()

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
                "source": f"builtin_cleanroom_{BUILTIN_METHOD_COUNT}_methods",
                "option_set": op,
                "found": False,
                "known_methods_count": BUILTIN_METHOD_COUNT,
                "known_methods": sorted(BUILTIN_METHOD_PROFILES.keys()),
                "raw_summary_text": f"OptionSet '{op}' is not in the built-in {BUILTIN_METHOD_COUNT}-method catalog.",
            }
        return {
            "source": f"builtin_cleanroom_{BUILTIN_METHOD_COUNT}_methods",
            "option_set": op,
            "found": True,
            "models_count": 2,
            **info,
            "raw_summary_text": (
                f"{op} ({info['archetype']}): Vapor={info['vapor_model']}, Liquid={info['liquid_model']}, "
                f"P_max~{info['max_recommended_bar']} bar, LLE={info['supports_lle']}. Best for: {info['best_for']}"
            ),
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

        # Standalone Clean-Room multi-regime decision tree over 51 OptionSets
        proc = process.strip().lower()
        ph = phases.strip().upper()

        def _tags(c: str) -> set[str]:
            return set(PUBLIC_SPECIES_HANDBOOK.get(c, {}).get("tags", []))

        has_ions = any(bool(re.search(r"[+-]\d*$", c)) or ("ion" in _tags(c)) for c in comps)
        has_water = any(c in ("H2O", "WATER") or ("water" in _tags(c)) for c in comps)
        has_hf = any(c in ("HF", "HYDROGEN-FLUORIDE") or ("hf" in _tags(c)) for c in comps)
        has_acid = any("associating_acid" in _tags(c) and "hf" not in _tags(c) for c in comps)
        has_amine = any("amine" in _tags(c) for c in comps) or proc in ("amine", "acidgas")
        has_acid_gas = any("acid_gas" in _tags(c) for c in comps)
        has_polar = any(("polar" in _tags(c)) or ("alcohol" in _tags(c)) or ("water" in _tags(c)) for c in comps)
        all_hc_or_gas = all(("hydrocarbon" in _tags(c)) or ("light_gas" in _tags(c)) for c in comps)
        is_lle = ph in ("LLE", "VLLE") or proc in ("lle", "vlle", "extraction", "decanter")

        candidates: list[dict[str, Any]] = []
        if len(comps) == 1 and has_water:
            candidates = [
                {"option_set": "STEAMNBS", "score": 98.0, "reasons": ["Pure water/steam: NBS/NRC steam tables give exact properties."], "warnings": []},
                {"option_set": "IAPWS-95", "score": 97.0, "reasons": ["Highest-precision international Helmholtz EOS for pure H2O."], "warnings": []},
                {"option_set": "STEAM-TA", "score": 85.0, "reasons": ["Legacy ASME steam table option."], "warnings": []},
            ]
        elif has_hf and has_water:
            candidates = [
                {"option_set": "ENRTL-HF", "score": 97.0, "reasons": ["Dedicated aqueous HF hexamerization + electrolyte NRTL model."], "warnings": []},
                {"option_set": "ELECNRTL", "score": 82.0, "reasons": ["General aqueous electrolyte fallback."], "warnings": ["Does not model HF vapor hexamerization."]},
            ]
        elif has_amine and has_acid_gas:
            candidates = [
                {"option_set": "ENRTL-RK", "score": 96.0, "reasons": ["Standard amine / acid-gas capture model (pair with ACIDGAS databank)."], "warnings": ["Requires ACIDGAS databank or explicit GMENCC pairs to avoid PDH-only collapse."]},
                {"option_set": "ELECNRTL", "score": 91.0, "reasons": ["General aqueous electrolyte NRTL with CHEMISTRY + TRUE-COMPS=YES."], "warnings": []},
            ]
        elif proc in ("brine", "co-precipitation", "salting"):
            candidates = [
                {"option_set": "PITZER", "score": 96.0, "reasons": ["Gold standard for concentrated brines (> 6 m) and multi-salt co-precipitation."], "warnings": ["Ternary GMPTPS must be written via COM InsertRow(0,0)."]},
                {"option_set": "B-PITZER", "score": 92.0, "reasons": ["Bromley-Pitzer virial model for concentrated aqueous salts."], "warnings": []},
                {"option_set": "ELECNRTL", "score": 90.0, "reasons": ["General aqueous electrolyte model with broad ion-pair coverage."], "warnings": []},
                {"option_set": "ENRTLSAC", "score": 84.0, "reasons": ["Useful for organic + salt co-precipitation screening."], "warnings": []},
            ]
        elif has_ions or proc in ("electrolyte", "salt", "precipitation"):
            candidates = [
                {"option_set": "ELECNRTL", "score": 96.0, "reasons": ["Preferred default for aqueous strong/weak electrolytes, salts, acids, and salting-out."], "warnings": ["Define CHEMISTRY + TRUE-COMPS=YES."]},
                {"option_set": "PITZER", "score": 89.0, "reasons": ["High accuracy for concentrated brines and multi-salt solubility."], "warnings": ["Ternary GMPTPS requires COM InsertRow(0,0)."]},
                {"option_set": "ENRTL-RK", "score": 82.0, "reasons": ["Unsymmetric eNRTL + RK vapor EOS."], "warnings": ["Ensure GMENCC coverage."]},
            ]
        elif has_acid:
            candidates = [
                {"option_set": "NRTL-HOC", "score": 96.0, "reasons": ["Hayden-O'Connell vapor model captures carboxylic acid dimerization accurately."], "warnings": ["Ensure NRTL binary parameters are active."]},
                {"option_set": "UNIQ-HOC", "score": 92.0, "reasons": ["UNIQUAC liquid + Hayden-O'Connell vapor dimerization."], "warnings": ["Ensure UNIQ BIPs are active."]},
                {"option_set": "NRTL-NTH", "score": 86.0, "reasons": ["Alternative Nothnagel vapor-phase dimerization model."], "warnings": []},
            ]
        elif proc in ("polymer", "polymerization"):
            candidates = [
                {"option_set": "PC-SAFT", "score": 95.0, "reasons": ["Leading EOS for polymer-solvent phase equilibria across wide P/T."], "warnings": ["Requires pure SAFT segment parameters."]},
                {"option_set": "POLYNRTL", "score": 92.0, "reasons": ["Activity-coefficient model tailored for polar polymer solutions."], "warnings": []},
            ]
        elif proc in ("solids", "coal", "biomass", "drying", "fluidbed"):
            candidates = [
                {"option_set": "SOLIDS", "score": 94.0, "reasons": ["Purpose-built property method for solids/PSD/NC processing."], "warnings": ["Set DEF-STREAMS to MIXCIPSD / MCINCPSD."]},
                {"option_set": "PENG-ROB", "score": 88.0, "reasons": ["Strong gas-phase EOS for gasification/combustion with solids."], "warnings": []},
            ]
        elif proc in ("refinery", "crude", "vacuum"):
            candidates = [
                {"option_set": "BK10", "score": 94.0 if pres_bar <= 5.0 else 80.0, "reasons": ["Braun K-10 specialized for vacuum/low-P heavy crude towers."], "warnings": []},
                {"option_set": "PENG-ROB", "score": 93.0, "reasons": ["Broad-range refinery hydrocarbon EOS."], "warnings": []},
                {"option_set": "GRAYSON", "score": 88.0, "reasons": ["Hydrotreating / hydrogen-rich refinery VLE."], "warnings": []},
                {"option_set": "CHAO-SEA", "score": 84.0, "reasons": ["Classic refinery light/heavy hydrocarbon VLE."], "warnings": []},
            ]
        elif has_polar and pres_bar >= 15.0:
            candidates = [
                {"option_set": "PSRK", "score": 94.0, "reasons": ["Predictive SRK with UNIFAC gE mixing excels for high-pressure polar + gas mixtures."], "warnings": []},
                {"option_set": "PRWS", "score": 91.0, "reasons": ["Peng-Robinson + Wong-Sandler handles high-P non-ideal polar mixtures rigorously."], "warnings": ["Requires fitted NRTL/UNIQUAC + k_ij."]},
                {"option_set": "CPA", "score": 90.0, "reasons": ["Cubic-Plus-Association models high-P water/glycol/alcohol + gas hydrogen bonding."], "warnings": []},
                {"option_set": "PC-SAFT", "score": 88.0, "reasons": ["Advanced associating EOS for high-pressure polar fluids."], "warnings": []},
            ]
        elif all_hc_or_gas or pres_bar >= 15.0 or proc in ("oil", "gas", "high_pressure", "syngas", "cryogenic"):
            candidates = [
                {"option_set": "PENG-ROB", "score": 95.0, "reasons": ["Industry standard cubic EOS for hydrocarbons, syngas, and high-pressure processes."], "warnings": ["Verify pure Tc/Pc and binary PRKBV."]},
                {"option_set": "RK-SOAVE", "score": 92.0, "reasons": ["Proven cubic EOS for light hydrocarbons and hydrogen-rich gas streams."], "warnings": []},
                {"option_set": "PR-BM", "score": 90.0, "reasons": ["Boston-Mathias alpha improves high-temperature supercritical hydrocarbon accuracy."], "warnings": []},
                {"option_set": "LK-PLOCK", "score": 86.0 if temp_c < 0.0 else 78.0, "reasons": ["High precision for cryogenic gas processing & air separation."], "warnings": []},
            ]
        else:
            candidates = [
                {"option_set": "NRTL-RK", "score": 94.0 if pres_bar > 2.0 else 91.0, "reasons": ["Polar non-ideal VLE, azeotropes, and LLE/VLLE up to ~15 bar."], "warnings": ["Ensure NRTL BIPs are loaded (avoid `/ NOASPENPCD` without BPVAL)."]},
                {"option_set": "NRTL", "score": 93.0 if pres_bar <= 2.0 else 86.0, "reasons": ["Standard low-pressure polar activity-coefficient model for VLE/LLE/VLLE."], "warnings": ["Verify NRTL BIP coverage."]},
                {"option_set": "UNIQUAC", "score": 90.0, "reasons": ["Strong alternative for polar mixtures and LLE/VLLE."], "warnings": ["Verify UNIQ BIP coverage."]},
                {"option_set": "UNIF-DMD", "score": 83.0, "reasons": ["Predictive Modified UNIFAC (Dortmund) when experimental BIPs are unavailable."], "warnings": []},
            ]
            if not is_lle and not nonideal and proc not in ("azeotrope",):
                candidates.append(
                    {"option_set": "WILSON", "score": 82.0, "reasons": ["Accurate single-liquid-phase polar VLE (never use if 2 liquid phases can form)."], "warnings": ["Cannot model LLE/VLLE."]}
                )
                candidates.append(
                    {"option_set": "IDEAL", "score": 65.0, "reasons": ["Fast baseline for near-ideal low-pressure screening."], "warnings": ["Cannot capture azeotropes or non-ideal activity."]}
                )

        ranked = sorted(candidates, key=lambda x: -x["score"])[: max(1, top_n)]
        for i, item in enumerate(ranked, 1):
            item["rank"] = i
            prof = BUILTIN_METHOD_PROFILES.get(item["option_set"], {})
            item["archetype"] = prof.get("archetype", "custom")

        top_op = ranked[0]["option_set"]
        db = self.config.default_databank
        comp_lines = "\n".join(
            f"    {c[:8]} {PUBLIC_SPECIES_HANDBOOK.get(c, {}).get('name', c)}" for c in comps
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
            "source": f"builtin_cleanroom_{BUILTIN_METHOD_COUNT}_methods",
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

        op = opset.strip().upper()
        pairs = [(comps[i], comps[j]) for i in range(len(comps)) for j in range(i + 1, len(comps))]
        is_gamma = any(k in op for k in ("NRTL", "UNIQ", "WILSON"))
        est_lines = (
            ["ESTIMATE", *[f"    {('UNIQ' if 'UNIQ' in op else 'NRTL')} {a} {b} UNIFAC" for a, b in pairs]]
            if is_gamma
            else []
        )
        return {
            "source": "builtin_cleanroom",
            "option_set": op,
            "status": "WARN" if (noaspenpcd and is_gamma) else "PASS",
            "pairs": [list(p) for p in pairs],
            "guidance": (
                "Remove `/ NOASPENPCD` from DATABANKS so Aspen Plus loads its own licensed binary databanks "
                "on import, OR supply explicit `PROP-DATA` `BPVAL` / `ESTIMATE ... UNIFAC` lines."
            ),
            "patch_text": "\n".join(est_lines),
        }
