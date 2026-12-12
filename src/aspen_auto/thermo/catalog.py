"""Clean-Room catalog of 80 major Aspen Plus OptionSets grounded in published chemical engineering thermodynamics."""
from __future__ import annotations

from typing import Any

# Tuple schema:
# (opset, family, vapor_model, liquid_model, primary_bip, p_max_bar, lle_ok, best_for, silent_risks)
_RAW_METHODS: list[tuple[str, str, str, str, str | None, float, bool, str, list[str]]] = [
    # --- Activity Coefficient Family (24) ---
    ("NRTL", "gamma_ig", "Ideal Gas", "NRTL (Renon-Prausnitz)", "NRTL", 5.0, True, "Low-pressure polar non-ideal mixtures, azeotropes, VLE & LLE/VLLE.", ["Missing NRTL BIPs silently fall back to ideal solution (gamma = 1)."]),
    ("NRTL-RK", "gamma_rk", "Redlich-Kwong EOS", "NRTL", "NRTL", 15.0, True, "Moderate-pressure polar non-ideal mixtures, azeotropes, and LLE/VLLE up to ~15 bar.", ["Missing NRTL BIPs silently fall back to gamma = 1."]),
    ("NRTL-HOC", "gamma_hoc", "Hayden-O'Connell", "NRTL", "NRTL", 10.0, True, "Polar systems with associating carboxylic acids (acetic/formic acid vapor dimerization).", ["Omitting HOC distorts carboxylic acid VLE."]),
    ("NRTL-2", "gamma_ig", "Ideal Gas", "NRTL (Dataset 2)", "NRTL", 5.0, True, "Alternate NRTL parameter set (often used for LLE-fitted parameter sets).", ["Verify Dataset 2 BPVAL parameters are populated."]),
    ("NRTL-NTH", "gamma_nth", "Nothnagel", "NRTL", "NRTL", 10.0, True, "Polar mixtures with vapor-phase dimerization modeled via Nothnagel EOS.", ["Verify Nothnagel association parameters."]),
    ("NRTL-SAC", "gamma_sac", "Ideal Gas / RK", "NRTL-SAC (Segment Activity Coeff)", "NRTL", 10.0, True, "Pharmaceutical & specialty chemical solid-liquid solubility screening using molecular segments.", ["Requires hydrophobic/polar/hydrophilic segment descriptors."]),
    ("UNIQUAC", "gamma_ig", "Ideal Gas", "UNIQUAC", "UNIQ", 5.0, True, "Polar non-ideal VLE/LLE/VLLE, especially molecules differing significantly in size.", ["Missing UNIQ BIPs silently degrade to combinatorial-only."]),
    ("UNIQ-RK", "gamma_rk", "Redlich-Kwong EOS", "UNIQUAC", "UNIQ", 15.0, True, "Moderate-pressure polar VLE/LLE/VLLE with RK vapor fugacity.", ["Missing UNIQ BIPs silently degrade."]),
    ("UNIQ-HOC", "gamma_hoc", "Hayden-O'Connell", "UNIQUAC", "UNIQ", 10.0, True, "Carboxylic acid dimerizing systems using UNIQUAC liquid phase.", ["Verify UNIQ BIPs & HOC eta parameters."]),
    ("UNIQ-2", "gamma_ig", "Ideal Gas", "UNIQUAC (Dataset 2)", "UNIQ", 5.0, True, "Secondary UNIQUAC parameter set for separate VLE/LLE datasets.", ["Verify Dataset 2 UNIQ BIPs."]),
    ("UNIQ-NTH", "gamma_nth", "Nothnagel", "UNIQUAC", "UNIQ", 10.0, True, "UNIQUAC liquid + Nothnagel vapor association.", ["Verify Nothnagel parameters."]),
    ("WILSON", "gamma_ig", "Ideal Gas", "Wilson", "WILSON", 5.0, False, "Single-liquid-phase polar VLE only (e.g., alcohol-water, aromatics). NEVER for LLE/VLLE.", ["Mathematically incapable of predicting two liquid phases (Dead-End #10)."]),
    ("WILS-RK", "gamma_rk", "Redlich-Kwong EOS", "Wilson", "WILSON", 15.0, False, "Moderate-pressure single-liquid-phase polar VLE.", ["Cannot model LLE / VLLE / decanters."]),
    ("WILS-HOC", "gamma_hoc", "Hayden-O'Connell", "Wilson", "WILSON", 10.0, False, "Single-liquid-phase carboxylic acid VLE with vapor dimerization.", ["Cannot model LLE / VLLE."]),
    ("WILS-NTH", "gamma_nth", "Nothnagel", "Wilson", "WILSON", 10.0, False, "Single-liquid-phase polar VLE with Nothnagel dimerization.", ["Cannot model LLE / VLLE."]),
    ("WILS-2", "gamma_ig", "Ideal Gas", "Wilson (Dataset 2)", "WILSON", 5.0, False, "Secondary Wilson parameter set for single-phase polar VLE.", ["Cannot model LLE / VLLE."]),
    ("WILS-HF", "gamma_hf", "HF Hexamerization EOS", "Wilson", "WILSON", 15.0, False, "Anhydrous / low-water HF + hydrocarbon VLE with HF vapor hexamerization.", ["Cannot model LLE / VLLE."]),
    ("VANLAAR", "gamma_ig", "Ideal Gas", "Van Laar", "VL", 5.0, True, "Simple binary/ternary non-ideal liquid mixtures.", ["Less accurate than NRTL/UNIQUAC for multicomponent polar systems."]),
    ("VANL-RK", "gamma_rk", "Redlich-Kwong EOS", "Van Laar", "VL", 15.0, True, "Moderate-pressure simple non-ideal mixtures using Van Laar + RK vapor.", ["Limited multicomponent accuracy."]),
    ("VANL-HOC", "gamma_hoc", "Hayden-O'Connell", "Van Laar", "VL", 10.0, True, "Carboxylic acid binary systems with Van Laar liquid + HOC vapor.", ["Verify HOC association parameters."]),
    ("MARGULES", "gamma_ig", "Ideal Gas", "Margules", "MRG", 5.0, True, "Simple symmetric/asymmetric liquid activity mixtures.", ["Limited multicomponent extrapolation."]),
    ("SCATCHARD", "gamma_ig", "Ideal Gas", "Scatchard-Hildebrand Regular Solution", None, 10.0, False, "Non-polar hydrocarbon liquid mixtures using solubility parameters.", ["Unsuitable for hydrogen-bonding polar mixtures."]),
    ("COSMOSAC", "predictive", "Ideal Gas / RK", "COSMO-SAC (Quantum Sigma Profile)", None, 10.0, True, "First-principles predictive VLE/LLE/solubility from quantum-chemical sigma profiles.", ["Requires sigma-profile pure component data."]),
    ("REDLICH-KISTER", "gamma_ig", "Ideal Gas", "Redlich-Kister Polynomial gE", "RKPOLY", 5.0, True, "High-precision binary excess Gibbs polynomial fitting.", ["Primarily for binary mixtures."]),
    # --- Cubic & Advanced EOS Family (21) ---
    ("PENG-ROB", "eos", "Peng-Robinson EOS", "Peng-Robinson EOS", "PRKBV", 500.0, True, "Industry standard for hydrocarbons, natural gas, syngas, refinery & high-pressure processes.", ["Missing Tc/Pc silently fall back to dummy constants; weak for strong polar/electrolytes."]),
    ("PR-BM", "eos", "Peng-Robinson (Boston-Mathias)", "Peng-Robinson (Boston-Mathias)", "PRKBV", 500.0, True, "High-temperature / supercritical hydrocarbon & gas processing with Boston-Mathias alpha.", ["Verify PRKBV for non-hydrocarbon pairs."]),
    ("PRMHV2", "eos_gex", "PR + MHV2 (Modified Huron-Vidal)", "PR + MHV2 (UNIFAC/NRTL)", "UNIFAC", 300.0, True, "High-pressure polar + supercritical gas mixtures combining PR EOS with gE mixing rules.", ["Requires UNIFAC groups or gE parameters."]),
    ("PRWS", "eos_gex", "PR + Wong-Sandler", "PR + Wong-Sandler", "NRTL", 300.0, True, "High-pressure non-ideal polar mixtures using Wong-Sandler mixing rule.", ["Requires NRTL/UNIQUAC + Wong-Sandler k_ij."]),
    ("PRV2", "eos", "Peng-Robinson (Volume-Translated)", "Peng-Robinson (Volume-Translated)", "PRKBV", 500.0, True, "Improved liquid density accuracy over standard Peng-Robinson.", ["Verify volume-translation parameters."]),
    ("PSRK", "eos_gex", "Predictive SRK (Holderbaum-Gmehling)", "Predictive SRK", "PSRK", 300.0, True, "Predictive high-pressure polar + light-gas VLE when experimental BIPs are unavailable.", ["Requires UNIFAC/PSRK functional groups."]),
    ("RK-SOAVE", "eos", "Soave-Redlich-Kwong EOS", "Soave-Redlich-Kwong EOS", "RKSKBV", 500.0, True, "Hydrocarbons, gas processing, hydrogen-rich and refinery light ends.", ["Less accurate liquid density than PR; poor for strong polar liquids."]),
    ("SRK", "eos", "SRK (Kabadi-Danner / Standard)", "SRK", "RKSKBV", 500.0, True, "Hydrocarbon-water and gas processing with standard SRK.", ["Verify water-hydrocarbon k_ij."]),
    ("RKS-BM", "eos", "SRK (Boston-Mathias)", "SRK (Boston-Mathias)", "RKSKBV", 500.0, True, "High-temperature hydrocarbon/syngas processes with Boston-Mathias alpha.", ["Verify RKSKBV."]),
    ("RKSMHV2", "eos_gex", "SRK + MHV2", "SRK + MHV2 (UNIFAC/NRTL)", "UNIFAC", 300.0, True, "High-pressure polar + gas mixtures combining SRK with MHV2 mixing rule.", ["Requires gE / UNIFAC parameters."]),
    ("RKSWS", "eos_gex", "SRK + Wong-Sandler", "SRK + Wong-Sandler", "NRTL", 300.0, True, "High-pressure non-ideal polar VLE using SRK + Wong-Sandler mixing rule.", ["Requires NRTL/UNIQUAC + k_ij."]),
    ("RK-ASPEN", "eos", "Redlich-Kwong-Aspen EOS", "Redlich-Kwong-Aspen EOS", "RKAKIJ", 300.0, True, "Polar & non-polar high-pressure chemicals via Mathias-Copeman/Aspen RK extension.", ["Requires polar RK-Aspen pure parameters."]),
    ("SR-POLAR", "eos", "Schwartzentruber-Renon Polar EOS", "Schwartzentruber-Renon", "SRPKIJ", 300.0, True, "High-pressure polar chemicals and supercritical extraction.", ["Needs polar parameters for accuracy."]),
    ("LK-PLOCK", "eos", "Lee-Kesler-Plocker", "Lee-Kesler-Plocker", "LKPKIJ", 500.0, False, "Cryogenic gas processing, air separation, and hydrocarbon enthalpy precision.", ["Not for polar/aqueous systems."]),
    ("BWRS", "eos", "Benedict-Webb-Rubin-Starling", "BWRS", "BWRS", 500.0, False, "High-accuracy cryogenic LNG / light hydrocarbon density & enthalpy.", ["Limited to light hydrocarbons and common gases."]),
    ("PC-SAFT", "saft", "Perturbed-Chain SAFT", "Perturbed-Chain SAFT", "PCSKIJ", 500.0, True, "Polymers, long-chain hydrocarbons, associating fluids, high-pressure phase equilibria.", ["Requires pure-component SAFT parameters (m, sigma, eps/k)."]),
    ("PERT-SAFT", "saft", "Simplified PC-SAFT", "Simplified PC-SAFT", "PCSKIJ", 500.0, True, "Simplified PC-SAFT variant for associating chemicals and polymers.", ["Requires SAFT segment parameters."]),
    ("CPA", "eos_assoc", "Cubic-Plus-Association EOS", "CPA EOS", "CPAKIJ", 500.0, True, "High-pressure water/glycol/alcohol + hydrocarbon/CO2 systems with hydrogen bonding.", ["Requires pure association parameters."]),
    ("GERG-2008", "eos", "GERG-2008 Multi-Parameter EOS", "GERG-2008", None, 700.0, False, "Custody-transfer accuracy natural gas, CO2, N2, H2, and LNG mixtures (ISO 20765-2).", ["Covers 21 standard natural-gas components only."]),
    ("REFPROP", "eos", "NIST REFPROP Helmholtz EOS", "NIST REFPROP", None, 1000.0, False, "Reference-grade pure refrigerants, CO2, cryogens, and standard fluid blends.", ["Requires local REFPROP library integration."]),
    ("PENG-ROB-2", "eos", "Peng-Robinson (Dataset 2)", "Peng-Robinson (Dataset 2)", "PRKBV", 500.0, True, "Alternate PR binary parameter set.", ["Verify Dataset 2 k_ij."]),
    # --- Electrolyte, Acid-Gas & Aqueous Family (12) ---
    ("ELECNRTL", "electrolyte", "Redlich-Kwong EOS", "Electrolyte NRTL (PDH + Born + NRTL)", "GMELCC", 50.0, True, "Preferred default for general aqueous electrolytes, salts, acids/bases, salting-out, precipitation.", ["Use CHEMISTRY + TRUE-COMPS=YES for accurate ionic speciation and pH."]),
    ("ENRTL-RK", "electrolyte", "Redlich-Kwong EOS", "Unsymmetric Electrolyte NRTL", "GMENCC", 50.0, True, "Amine / acid-gas capture (MEA/MDEA/PZ/NH3 + CO2/H2S) with ACIDGAS databank or explicit GMENCC.", ["Without ACIDGAS or explicit GMENCC, silently collapses to PDH-only (salting-out vanishes)."]),
    ("ENRTL-HF", "electrolyte", "HF Hexamerization EOS", "Electrolyte NRTL", "GMELCC", 30.0, True, "Aqueous hydrofluoric acid (HF) processes with vapor-phase HF hexamerization.", ["Specialized for HF systems."]),
    ("ENRTL-HG", "electrolyte", "Helgeson EOS / RK", "Electrolyte NRTL (Helgeson)", "GMELCC", 100.0, True, "High-temperature/pressure geochemical aqueous electrolytes (Helgeson equation).", ["Verify Helgeson ion parameters."]),
    ("PITZER", "electrolyte_pitzer", "Redlich-Kwong EOS", "Pitzer Virial Electrolyte Model", "GMPTB0", 50.0, True, "High-ionic-strength brines (> 6 molal) and multi-salt aqueous co-precipitation.", ["Ternary GMPTPS must be written via COM InsertRow(0,0), not .inp BPVAL/PPVAL."]),
    ("B-PITZER", "electrolyte_pitzer", "Redlich-Kwong EOS", "Bromley-Pitzer", "GMPTB0", 50.0, True, "Concentrated mixed-salt aqueous brines with Bromley-Pitzer correlations.", ["Same COM InsertRow rule for ternary GMPTPS."]),
    ("ENRTLSAC", "electrolyte", "Redlich-Kwong EOS", "eNRTL-SAC (Segment Activity Coeff)", "GMELCC", 30.0, True, "Pharmaceutical / organic-salt solubility and co-precipitation screening.", ["Requires SAC molecular segments."]),
    ("OLI", "electrolyte", "OLI Electrolyte Engine", "OLI Mixed-Solvent Electrolyte", "OLI", 100.0, True, "Rigorous third-party OLI electrolyte thermodynamics (requires OLI license).", ["Requires local OLI license integration."]),
    ("AMINES", "electrolyte", "Kent-Eisenberg Amine Model", "Kent-Eisenberg Amine Model", None, 70.0, False, "Legacy Kent-Eisenberg sweetening for MEA/DEA/MDEA + H2S/CO2; prefer ENRTL-RK for new designs.", ["Empirical equilibrium fit; limited outside classic amine loadings."]),
    ("APISOUR", "electrolyte", "API Sour Water Model", "Wilson-API Sour Water", None, 30.0, False, "Refinery sour water strippers (H2O + NH3 + H2S + CO2).", ["Specialized for dilute refinery sour water."]),
    ("SOUR-PR", "electrolyte", "Peng-Robinson + Sour Water", "PR + Sour Water Electrolytes", "PRKBV", 100.0, True, "Hydrocarbon + sour water (H2S/NH3/CO2) three-phase refinery separators.", ["Verify sour-water ion chemistry attachment."]),
    ("SOUR-SRK", "electrolyte", "SRK + Sour Water", "SRK + Sour Water Electrolytes", "RKSKBV", 100.0, True, "SRK variant for refinery hydrocarbon + sour water systems.", ["Verify sour-water ion chemistry attachment."]),
    # --- Predictive Group Contribution Family (7) ---
    ("UNIFAC", "predictive", "Ideal Gas", "Original UNIFAC", None, 5.0, False, "Predictive VLE when experimental BIPs are unavailable.", ["Requires UFGRP functional groups; use UNIF-LL for LLE."]),
    ("UNIF-LL", "predictive", "Ideal Gas", "UNIFAC-LLE", None, 5.0, True, "Predictive liquid-liquid extraction (LLE) when experimental BIPs are missing.", ["Not intended for high-precision VLE."]),
    ("UNIF-DMD", "predictive", "Ideal Gas / RK", "Modified UNIFAC (Dortmund)", None, 10.0, True, "Best general predictive group-contribution model for VLE, gamma_inf, and excess enthalpy.", ["Validate against experimental data before final plant design."]),
    ("UNIF-LBY", "predictive", "Ideal Gas", "Modified UNIFAC (Lyngby)", None, 10.0, True, "Alternative modified UNIFAC with temperature-dependent group interactions.", ["Requires Lyngby group definitions."]),
    ("UNIF-RK", "predictive", "Redlich-Kwong EOS", "Original UNIFAC", None, 15.0, False, "Moderate-pressure predictive VLE combining UNIFAC liquid with RK vapor.", ["Requires UFGRP definitions."]),
    ("UNIF-HOC", "predictive", "Hayden-O'Connell", "Original UNIFAC", None, 10.0, False, "Predictive VLE for carboxylic-acid mixtures with vapor dimerization.", ["Validate acid association behavior."]),
    ("UNIF-R4", "predictive", "Ideal Gas", "UNIFAC (Rel. 4 Table)", None, 5.0, False, "Legacy UNIFAC parameter revision for backward compatibility.", ["Prefer UNIF-DMD for new screening."]),
    # --- Polymers Family (6) ---
    ("POLYNRTL", "polymer", "Redlich-Kwong", "Polymer NRTL", "NRTL", 50.0, True, "Polymerization processes with polar monomers/solvents.", ["Requires polymer segment definitions."]),
    ("POLYSRK", "polymer", "Polymer SRK EOS", "Polymer SRK EOS", "RKSKBV", 300.0, True, "High-pressure olefin polymerization (LDPE/HDPE/PP) and devolatilization.", ["Requires polymer segment/MWD setup."]),
    ("POLYSL", "polymer", "Sanchez-Lacombe EOS", "Sanchez-Lacombe Lattice Fluid", "SLKIJ", 300.0, True, "Polymer-solvent phase equilibria, supercritical polymer processing, and foaming.", ["Requires lattice characteristic T*, P*, rho* parameters."]),
    ("POLYUF", "polymer", "Ideal Gas / RK", "UNIFAC-FV (Free Volume)", None, 15.0, True, "Predictive polymer-solvent activity coefficients using UNIFAC Free-Volume.", ["Requires polymer group & free-volume parameters."]),
    ("POLYSAFT", "polymer", "PC-SAFT Polymer", "PC-SAFT Polymer", "PCSKIJ", 500.0, True, "High-pressure polymer-monomer-solvent equilibria with PC-SAFT.", ["Requires polymer SAFT segment parameters."]),
    ("POLYFH", "polymer", "Ideal Gas / RK", "Flory-Huggins Polymer Model", "FHCHI", 10.0, True, "Classic Flory-Huggins chi-parameter polymer solution thermodynamics.", ["Requires polymer-solvent chi parameters."]),
    # --- Refinery, Steam, Ideal & Solids Family (10 -> 80 total) ---
    ("CHAO-SEA", "refinery", "Redlich-Kwong", "Chao-Seader (Regular Solution)", None, 140.0, False, "Classic refinery light/heavy hydrocarbon VLE (moderate T & P).", ["Legacy method; prefer PENG-ROB / RK-SOAVE for new designs."]),
    ("GRAYSON", "refinery", "Redlich-Kwong", "Grayson-Streed", None, 200.0, False, "Hydrogen-rich refinery hydrotreating / hydrocracking hydrocarbon VLE.", ["Legacy method; verify against PR/SRK."]),
    ("GRAYSON2", "refinery", "Redlich-Kwong", "Grayson-Streed (Updated)", None, 200.0, False, "Updated Grayson-Streed correlation for heavy refinery streams.", ["Legacy refinery correlation."]),
    ("BK10", "refinery", "Braun K-10", "Braun K-10", None, 10.0, False, "Vacuum and low-pressure heavy crude distillation towers (KOP(1)=0 paraffins, 1 aromatics).", ["Low-pressure heavy hydrocarbons only."]),
    ("MXBONNEL", "refinery", "Maxwell-Bonnell", "Maxwell-Bonnell Vapor Pressure", None, 5.0, False, "Heavy petroleum fraction / vacuum tower vapor pressure correlation.", ["Vacuum/heavy fractions only."]),
    ("STEAMNBS", "steam", "NBS/NRC Steam Tables", "NBS/NRC Steam Tables", None, 1000.0, False, "Pure water / steam power cycles, boilers, turbines, and utility headers.", ["Pure H2O only."]),
    ("STEAM-TA", "steam", "ASME 1967 Steam Tables", "ASME 1967 Steam Tables", None, 1000.0, False, "Legacy pure water/steam tables.", ["Pure H2O only; prefer STEAMNBS or IAPWS-95."]),
    ("IAPWS-95", "steam", "IAPWS-95 Helmholtz EOS", "IAPWS-95", None, 1000.0, False, "Highest-accuracy international standard equation of state for pure water/steam.", ["Pure H2O only."]),
    ("IDEAL", "ideal", "Ideal Gas", "Raoult's Law (gamma = 1)", None, 2.0, False, "Near-ideal low-pressure mixtures (e.g., close-boiling isomers) and fast initial screening.", ["Cannot predict azeotropes, LLE, or high-pressure fugacity."]),
    ("SOLIDS", "solids", "Ideal Gas / RK", "Solids + Conventional", None, 50.0, False, "Solids processing flowsheets (crushing, screening, drying, calcination, coal/biomass).", ["Ensure DEF-STREAMS matches CISOLID/NCPSD substreams."]),
]


def _build_method_profiles() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for op, fam, vap, liq, bip, pmax, lle, best, risks in _RAW_METHODS:
        out[op] = {
            "archetype": fam,
            "vapor_model": vap,
            "liquid_model": liq,
            "primary_binary_param": bip,
            "max_recommended_bar": pmax,
            "supports_lle": lle,
            "best_for": best,
            "silent_risks": risks,
        }
    return out


BUILTIN_METHOD_PROFILES: dict[str, dict[str, Any]] = _build_method_profiles()
BUILTIN_METHOD_COUNT: int = len(_RAW_METHODS)
