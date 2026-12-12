"""Standalone-first knowledge catalog, component lookup, local XML schema index, Help search, and dead-end guard."""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import re
import sqlite3
from typing import Any

from ..bridge import OptionalKBBridge
from ..config import AspenAutoConfig, get_config
from ..models import DeadEndHit, DeadEndReport
from .indexer import build_local_schema_index

# Built-in verified .inp recipes for the 25 core Aspen Plus unit operations
VERIFIED_BLOCK_SNIPPETS: dict[str, dict[str, Any]] = {
    "MIXER": {"status": "VERIFIED", "snippet": "BLOCK M1 MIXER\n    PARAM PRES=1.013", "ports": "IN=F1 F2 / OUT=P1"},
    "HEATER": {"status": "VERIFIED", "snippet": "BLOCK H1 HEATER\n    PARAM TEMP=95 PRES=1.013", "ports": "IN=F1 / OUT=P1"},
    "FLASH2": {"status": "VERIFIED", "snippet": "BLOCK F1 FLASH2\n    PARAM TEMP=80 PRES=1.013", "ports": "IN=F1 / OUT=V1 L1"},
    "PUMP": {"status": "VERIFIED", "snippet": "BLOCK P1 PUMP\n    PARAM PRES=5.0 EFF=0.75", "ports": "IN=F1 / OUT=P1"},
    "FSPLIT": {"status": "VERIFIED", "snippet": "BLOCK SP1 FSPLIT\n    FRAC PURGE 0.05", "ports": "IN=F1 / OUT=PURGE RECYCLE"},
    "RSTOIC": {
        "status": "VERIFIED",
        "snippet": "BLOCK R1 RSTOIC\n    PARAM TEMP=95 PRES=1.013\n    STOIC 1 MIXED A -1. / B 1.\n    CONV 1 MIXED A 0.85",
        "ports": "IN=F1 / OUT=P1",
    },
    "RCSTR": {
        "status": "VERIFIED",
        "snippet": "BLOCK R1 RCSTR\n    PARAM TEMP=95 PRES=1.013 VOL=10.0\n    REACTIONS RXN-IDS=R-1\n; COM patch for liquid phase: \\Data\\Blocks\\R1\\Input\\PHASE = 'L'",
        "ports": "IN=F1 / OUT=P1",
    },
    "RPLUG": {
        "status": "VERIFIED",
        "snippet": "BLOCK R1 RPLUG\n    PARAM TYPE=ISOTHERMAL LENGTH=5.0 DIAM=0.5 PRES=2.0 TEMP=250.0 NPOINT=20\n    REACTIONS RXN-IDS=R-1",
        "ports": "IN=F1 / OUT=P1",
    },
    "RGIBBS": {
        "status": "VERIFIED",
        "snippet": "BLOCK RG1 RGIBBS\n    PARAM PRES=1.013 TEMP=700\n    PROD H2 / CO / CO2 / H2O / CH4\n; Verify mass balance via ELEMENT/ATOM conservation, not total moles.",
        "ports": "IN=F1 / OUT=P1",
    },
    "RYIELD": {
        "status": "VERIFIED",
        "snippet": "BLOCK RY1 RYIELD\n    PARAM TEMP=100 PRES=1.013\n    MASS-YIELD MIXED PROD1 0.8 / PROD2 0.2",
        "ports": "IN=F1 / OUT=P1",
    },
    "REQUIL": {
        "status": "VERIFIED",
        "snippet": "BLOCK RE1 REQUIL\n    PARAM TEMP=150 PRES=2.0\n    REACTIONS RXN-IDS=R-EQ",
        "ports": "IN=F1 / OUT=P1",
    },
    "RBATCH": {
        "status": "VERIFIED",
        "snippet": "BLOCK RB1 RBATCH\n    PARAM TEMP=80 PRES=1.013\n    REACTIONS RXN-IDS=R-1",
        "ports": "IN=F1 / OUT=P1",
    },
    "RADFRAC": {
        "status": "VERIFIED",
        "snippet": (
            "BLOCK C1 RADFRAC\n"
            "    PARAM NSTAGE=20\n"
            "    COL-CONFIG CONDENSER=TOTAL\n"
            "    FEEDS FEED 10 ON-STAGE\n"
            "    PRODUCTS DIST 1 L / BTM 20 L\n"
            "    P-SPEC 1 1.01325\n"
            "    COL-SPECS MOLE-D=50.0 MOLE-RR=2.0"
        ),
        "ports": "IN=FEED / OUT=DIST BTM",
    },
    "HEATX": {
        "status": "VERIFIED",
        "snippet": (
            "BLOCK E1 HEATX\n"
            "    PARAM DELT-COLD=10.0 CALC-TYPE=DESIGN CALC-METHOD=SHORTCUT\n"
            "    FEEDS HOT=H-IN COLD=C-IN\n"
            "    OUTLETS-HOT H-OUT\n"
            "    OUTLETS-COLD C-OUT"
        ),
        "ports": "IN=H-IN C-IN / OUT=H-OUT C-OUT",
    },
    "COMPR": {"status": "HARVESTED", "snippet": "BLOCK K1 COMPR\n    PARAM TYPE=ISENTROPIC PRES=5.0 SEFF=0.78", "ports": "IN=F1 / OUT=P1"},
    "MCOMPR": {"status": "HARVESTED", "snippet": "BLOCK MK1 MCOMPR\n    PARAM NSTAGE=3 TYPE=ISENTROPIC PRES=15.0", "ports": "IN=F1 / OUT=P1"},
    "PIPE": {"status": "HARVESTED", "snippet": "BLOCK L1 PIPE\n    PARAM LENGTH=50.0 DIAM=0.1", "ports": "IN=F1 / OUT=P1"},
    "DECANTER": {"status": "HARVESTED", "snippet": "BLOCK D1 DECANTER\n    PARAM TEMP=40 PRES=1.013 L2-COMPS=H2O", "ports": "IN=F1 / OUT=L1 L2"},
    "EXTRACT": {"status": "HARVESTED", "snippet": "BLOCK EX1 EXTRACT\n    PARAM NSTAGE=6\n    FEEDS FEED 1 / SOLV 6\n    PRODUCTS RAFF 6 L1 / EXTR 1 L2", "ports": "IN=FEED SOLV / OUT=RAFF EXTR"},
    "CRUSHER": {"status": "VERIFIED", "snippet": "BLOCK CR1 CRUSHER\n    PARAM TYPE=JAW CSS=0.01 OSS=0.02", "ports": "IN=S1 / OUT=S2"},
    "SCREEN": {"status": "VERIFIED", "snippet": "BLOCK SC1 SCREEN\n    PARAM OPENING=0.005 EFF=0.9", "ports": "IN=S1 / OUT=OVER UNDER"},
    "CYCLONE": {"status": "VERIFIED", "snippet": "BLOCK CY1 CYCLONE\n    PARAM DIAM=0.5", "ports": "IN=G1 / OUT=GAS SOLIDS"},
    "FLUIDBED": {"status": "VERIFIED", "snippet": "BLOCK FB1 FLUIDBED\n    PARAM TEMP=850 PRES=1.013\n    REACTIONS RXN-ID=R-1", "ports": "IN=GAS SOLID / OUT=OFFGAS PROD"},
    "DRYER": {"status": "VERIFIED", "snippet": "BLOCK DR1 DRYER\n    PARAM TYPE=CONVECTIVE TEMP=120", "ports": "IN=WET GAS / OUT=DRY EXHAUST"},
    "CFUGE": {"status": "VERIFIED", "snippet": "BLOCK CF1 CFUGE\n    PARAM TYPE=PUSHER\n; Cake porosity valid envelope: [0.24, 0.95]", "ports": "IN=SLURRY / OUT=CAKE FILTRATE"},
}

# Built-in curated common industrial species (public chemical handbooks / NIST literature values)
# Used in standalone mode when no external component databank plugin is attached.
BUILTIN_COMPONENTS: dict[str, dict[str, Any]] = {
    "H2O": {"name": "WATER", "alias": "H2O", "casrn": "7732-18-5", "MW": 18.015, "TB": 373.15, "TC": 647.1, "PC": 22064000.0, "is_ion": False},
    "WATER": {"name": "WATER", "alias": "H2O", "casrn": "7732-18-5", "MW": 18.015, "TB": 373.15, "TC": 647.1, "PC": 22064000.0, "is_ion": False},
    "BENZENE": {"name": "BENZENE", "alias": "C6H6", "casrn": "71-43-2", "MW": 78.114, "TB": 353.24, "TC": 562.05, "PC": 4895000.0, "is_ion": False},
    "TOLUENE": {"name": "TOLUENE", "alias": "C7H8", "casrn": "108-88-3", "MW": 92.141, "TB": 383.78, "TC": 591.75, "PC": 4108000.0, "is_ion": False},
    "THF": {"name": "TETRAHYDROFURAN", "alias": "C4H8O", "casrn": "109-99-9", "MW": 72.106, "TB": 339.12, "TC": 540.15, "PC": 5190000.0, "is_ion": False},
    "TETRAHYDROFURAN": {"name": "TETRAHYDROFURAN", "alias": "C4H8O", "casrn": "109-99-9", "MW": 72.106, "TB": 339.12, "TC": 540.15, "PC": 5190000.0, "is_ion": False},
    "MEOH": {"name": "METHANOL", "alias": "CH4O", "casrn": "67-56-1", "MW": 32.042, "TB": 337.85, "TC": 512.64, "PC": 8097000.0, "is_ion": False},
    "METHANOL": {"name": "METHANOL", "alias": "CH4O", "casrn": "67-56-1", "MW": 32.042, "TB": 337.85, "TC": 512.64, "PC": 8097000.0, "is_ion": False},
    "ETOH": {"name": "ETHANOL", "alias": "C2H6O", "casrn": "64-17-5", "MW": 46.069, "TB": 351.44, "TC": 513.92, "PC": 6148000.0, "is_ion": False},
    "ETHANOL": {"name": "ETHANOL", "alias": "C2H6O", "casrn": "64-17-5", "MW": 46.069, "TB": 351.44, "TC": 513.92, "PC": 6148000.0, "is_ion": False},
    "ACETIC-ACID": {"name": "ACETIC-ACID", "alias": "C2H4O2", "casrn": "64-19-7", "MW": 60.052, "TB": 391.05, "TC": 591.95, "PC": 5786000.0, "is_ion": False, "associating_acid": True},
    "FORMIC-ACID": {"name": "FORMIC-ACID", "alias": "CH2O2", "casrn": "64-18-6", "MW": 46.025, "TB": 373.95, "TC": 588.0, "PC": 5810000.0, "is_ion": False, "associating_acid": True},
    "MEA": {"name": "MONOETHANOLAMINE", "alias": "C2H7NO", "casrn": "141-43-5", "MW": 61.084, "TB": 443.45, "TC": 678.2, "PC": 7120000.0, "is_ion": False, "amine": True},
    "MDEA": {"name": "METHYLDIETHANOLAMINE", "alias": "C5H13NO2", "casrn": "105-59-9", "MW": 119.163, "TB": 520.15, "TC": 741.9, "PC": 4210000.0, "is_ion": False, "amine": True},
    "CO2": {"name": "CARBON-DIOXIDE", "alias": "CO2", "casrn": "124-38-9", "MW": 44.010, "TB": 194.67, "TC": 304.21, "PC": 7383000.0, "is_ion": False, "acid_gas": True},
    "H2S": {"name": "HYDROGEN-SULFIDE", "alias": "H2S", "casrn": "7783-06-4", "MW": 34.081, "TB": 212.84, "TC": 373.53, "PC": 8963000.0, "is_ion": False, "acid_gas": True},
    "CH4": {"name": "METHANE", "alias": "CH4", "casrn": "74-82-8", "MW": 16.043, "TB": 111.66, "TC": 190.56, "PC": 4599000.0, "is_ion": False, "hydrocarbon": True},
    "METHANE": {"name": "METHANE", "alias": "CH4", "casrn": "74-82-8", "MW": 16.043, "TB": 111.66, "TC": 190.56, "PC": 4599000.0, "is_ion": False, "hydrocarbon": True},
    "C2H6": {"name": "ETHANE", "alias": "C2H6", "casrn": "74-84-0", "MW": 30.070, "TB": 184.55, "TC": 305.32, "PC": 4872000.0, "is_ion": False, "hydrocarbon": True},
    "C3H8": {"name": "PROPANE", "alias": "C3H8", "casrn": "74-98-6", "MW": 44.097, "TB": 231.02, "TC": 369.83, "PC": 4248000.0, "is_ion": False, "hydrocarbon": True},
    "H2": {"name": "HYDROGEN", "alias": "H2", "casrn": "1333-74-0", "MW": 2.016, "TB": 20.39, "TC": 33.19, "PC": 1313000.0, "is_ion": False},
    "CO": {"name": "CARBON-MONOXIDE", "alias": "CO", "casrn": "630-08-0", "MW": 28.010, "TB": 81.66, "TC": 132.92, "PC": 3499000.0, "is_ion": False},
    "N2": {"name": "NITROGEN", "alias": "N2", "casrn": "7727-37-9", "MW": 28.014, "TB": 77.35, "TC": 126.20, "PC": 3400000.0, "is_ion": False},
    "O2": {"name": "OXYGEN", "alias": "O2", "casrn": "7782-44-7", "MW": 31.999, "TB": 90.19, "TC": 154.58, "PC": 5043000.0, "is_ion": False},
    "NH3": {"name": "AMMONIA", "alias": "NH3", "casrn": "7664-41-7", "MW": 17.031, "TB": 239.82, "TC": 405.65, "PC": 11280000.0, "is_ion": False},
    "NMP": {"name": "N-METHYL-2-PYRROLIDONE", "alias": "C5H9NO", "casrn": "872-50-4", "MW": 99.133, "TB": 475.15, "TC": 721.6, "PC": 4520000.0, "is_ion": False},
    "NA+": {"name": "NA+", "alias": "NA+", "casrn": "17341-25-2", "MW": 22.990, "CHARGE": 1.0, "is_ion": True},
    "CL-": {"name": "CL-", "alias": "CL-", "casrn": "16887-00-6", "MW": 35.453, "CHARGE": -1.0, "is_ion": True},
    "SO4--": {"name": "SO4--", "alias": "SO4--", "casrn": "14808-79-8", "MW": 96.063, "CHARGE": -2.0, "is_ion": True},
    "FE+3": {"name": "FE+3", "alias": "FE+3", "casrn": "20074-52-6", "MW": 55.845, "CHARGE": 3.0, "is_ion": True},
    "NO3-": {"name": "NO3-", "alias": "NO3-", "casrn": "14797-55-8", "MW": 62.005, "CHARGE": -1.0, "is_ion": True},
    "H3O+": {"name": "H3O+", "alias": "H3O+", "casrn": "13968-08-6", "MW": 19.023, "CHARGE": 1.0, "is_ion": True},
    "OH-": {"name": "OH-", "alias": "OH-", "casrn": "14280-30-9", "MW": 17.007, "CHARGE": -1.0, "is_ion": True},
}

# Built-in fallback schema variables for offline/CI operation before `aspen-cli init-index` is run
BUILTIN_CORE_SCHEMA: list[dict[str, Any]] = [
    {"target": "BlockRadFrac", "n_features": 12, "types": {"DoubleWithUnit": 10, "Integer": 2}, "features": [
        {"name": "NSTAGE", "type": "Integer"}, {"name": "BASIS_RR", "type": "DoubleWithUnit"},
        {"name": "BASIS_D", "type": "DoubleWithUnit"}, {"name": "COND_DUTY", "type": "DoubleWithUnit"},
        {"name": "REB_DUTY", "type": "DoubleWithUnit"}, {"name": "B_TEMP", "type": "DoubleWithUnit"},
        {"name": "B_PRES", "type": "DoubleWithUnit"}, {"name": "MOLE_D", "type": "DoubleWithUnit"},
        {"name": "MOLE_B", "type": "DoubleWithUnit"}, {"name": "MOLE_RR", "type": "DoubleWithUnit"},
        {"name": "MAXOL", "type": "Integer"}, {"name": "ALGORITHM", "type": "String"},
    ]},
    {"target": "BlockRCSTR", "n_features": 7, "types": {"DoubleWithUnit": 5, "String": 2}, "features": [
        {"name": "TEMP", "type": "DoubleWithUnit"}, {"name": "PRES", "type": "DoubleWithUnit"},
        {"name": "VOL", "type": "DoubleWithUnit"}, {"name": "QCALC", "type": "DoubleWithUnit"},
        {"name": "PHASE", "type": "String"}, {"name": "BLKSTAT", "type": "Integer"},
        {"name": "CATWT", "type": "DoubleWithUnit"},
    ]},
    {"target": "BlockFlash2", "n_features": 6, "types": {"DoubleWithUnit": 5, "Integer": 1}, "features": [
        {"name": "TEMP", "type": "DoubleWithUnit"}, {"name": "PRES", "type": "DoubleWithUnit"},
        {"name": "VFRAC", "type": "DoubleWithUnit"}, {"name": "QCALC", "type": "DoubleWithUnit"},
        {"name": "B_TEMP", "type": "DoubleWithUnit"}, {"name": "BLKSTAT", "type": "Integer"},
    ]},
    {"target": "BlockHeater", "n_features": 6, "types": {"DoubleWithUnit": 5, "Integer": 1}, "features": [
        {"name": "TEMP", "type": "DoubleWithUnit"}, {"name": "PRES", "type": "DoubleWithUnit"},
        {"name": "VFRAC", "type": "DoubleWithUnit"}, {"name": "DUTY", "type": "DoubleWithUnit"},
        {"name": "QCALC", "type": "DoubleWithUnit"}, {"name": "BLKSTAT", "type": "Integer"},
    ]},
]

BUILTIN_KOP_MODELS: dict[str, Any] = {
    "PITZER": {
        "KOP(1)": [
            {"value": "0", "description": "Default unsymmetrical mixing (Pitzer-1975 rational approximation)"},
            {"value": "1", "description": "Numerical quadrature for unsymmetrical electrostatic mixing E_theta"},
        ]
    },
    "BK10": {
        "KOP(1)": [
            {"value": "0", "description": "Treat pseudocomponents as paraffins (default)"},
            {"value": "1", "description": "Treat pseudocomponents as aromatics"},
        ]
    },
    "GMRENON": {
        "KOP(1)": [
            {"value": "0", "description": "Standard NRTL activity coefficient model"},
        ]
    },
}

DEAD_END_RULES: list[dict[str, Any]] = [
    {"id": 1, "name": "IHapp.RunScript", "pattern": r"\bRunScript\b", "why_dead": "Confirmed no-op in Aspen Plus automation.", "recommended_alternative": "Use COM Tree reads/writes + .inp text import (InitFromFile2)."},
    {"id": 2, "name": "Headless bare aspen.exe", "pattern": r"\baspen\.exe\b", "why_dead": "Requires separate batch license on many workstations.", "recommended_alternative": "Drive Apwn.Document COM via pure-ASCII staging."},
    {"id": 3, "name": "ASC / EO COM Object Model", "pattern": r"\b(EngineSimulation|ResolveBlock|IASCSimulation|ASCclasslib)\b", "why_dead": "ASC/EO COM interfaces are ACM-focused and dormant for standard Aspen Plus flowsheets.", "recommended_alternative": "Use \\Data\\Setup\\Sim-Options\\Input\\PARADIGM='EO'."},
    {"id": 4, "name": "SC_METHOD headless creation", "pattern": r"\bSC_METHOD\b", "why_dead": "Leaves objects UNDERSPEC without interactive GUI dialogs.", "recommended_alternative": "Create blocks/analysis objects via .inp import."},
    {"id": 5, "name": "Offline .apw binary rewrite", "pattern": r"\.(apw)\b.*(edit|patch|rewrite|modify)|iwd\s*(write|patch)", "why_dead": ".apw embeds proprietary binary tree serialization.", "recommended_alternative": "Always author/patch .inp or ASCII .bkp text and save via app.SaveAs()."},
    {"id": 6, "name": "IAPServerRte parameters", "pattern": r"\bIAPServerRte\b", "why_dead": "RTE parameter API returns UNKNOWN for Aspen Plus flowsheets.", "recommended_alternative": "Read/write \\Data Tree nodes via Apwn.Document."},
    {"id": 7, "name": "CASE-STUDY dead contract", "pattern": r"\bCASE-STUDY\b", "why_dead": "Parser accepts CASE-STUDY syntax, but the engine does not execute cases.", "recommended_alternative": "Use a multi-VARY SENSITIVITY grid or warm-session SDK sweep."},
    {"id": 8, "name": "Total mole balance on reactive/RGibbs systems", "pattern": r"(RGIBBS|REQUIL|RCSTR).{0,80}(total\s+mole\s+balance|总摩尔守恒)", "why_dead": "Chemical reactions do not conserve total moles.", "recommended_alternative": "Verify ELEMENT/ATOM conservation and total MASS conservation."},
    {"id": 9, "name": "LHHW text-level chemical substitution", "pattern": r"\bLHHW\b.{0,80}(replace|substitut|化学替换|hand-?write)", "why_dead": "LHHW multi-table DFORCE/ADSORP/REAC-ACT indexing breaks on naive text substitution.", "recommended_alternative": "Start from a verified template, prune verbatim, and mutate values via COM."},
    {"id": 10, "name": "WILSON for LLE / VLLE", "pattern": r"\bWILSON\b.{0,80}\b(LLE|VLLE|DECANTER|3-?PHASE)\b|\b(LLE|VLLE|DECANTER)\b.{0,80}\bWILSON\b", "why_dead": "Wilson equation mathematically cannot predict liquid-liquid phase splitting.", "recommended_alternative": "Use NRTL or UNIQUAC with verified LLE/VLE binary parameters."},
    {"id": 11, "name": "Explicit REBOILER=KETTLE on RadFrac", "pattern": r"REBOILER\s*=\s*KETTLE", "why_dead": "Explicit REBOILER=KETTLE triggers parser/DOF issues in .inp decks.", "recommended_alternative": "Omit REBOILER for standard kettle default, or use REBOILER=NONE for coupled columns."},
    {"id": 12, "name": "Pitzer GMPTPS via .inp BPVAL/PPVAL", "pattern": r"\bGMPTPS\b.{0,60}\b(BPVAL|PPVAL)\b|\b(BPVAL|PPVAL)\b.{0,60}\bGMPTPS\b", "why_dead": ".inp PPVAL fails parsing and BPVAL drops the 3rd ion CID2B.", "recommended_alternative": "Use COM Elements.InsertRow(0, 0) on GMPTPS-1 after loading."},
]


@lru_cache(maxsize=8)
def _load_json_cached(path_str: str) -> Any:
    return json.loads(Path(path_str).read_text(encoding="utf-8"))


def _suggest_cid(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9+\-]", "", name.upper())
    return s[:8] if s else "COMP1"


class CatalogService:
    """Standalone-first catalog with optional local XML index and optional KB plugin."""

    def __init__(
        self,
        config: AspenAutoConfig | None = None,
        bridge: OptionalKBBridge | None = None,
    ) -> None:
        self.config = config or get_config()
        self.bridge = bridge or OptionalKBBridge(self.config)

    def init_local_index(
        self,
        *,
        engine_dat_dir: str | Path | None = None,
        output_path: str | Path | None = None,
    ) -> dict[str, Any]:
        return build_local_schema_index(self.config, engine_dat_dir=engine_dat_dir, output_path=output_path)

    def _load_schema_entries(self) -> tuple[list[dict[str, Any]], str]:
        if self.config.local_schema_index_path.exists():
            d = _load_json_cached(str(self.config.local_schema_index_path))
            return list(d.get("blocks", [])) + list(d.get("others", [])), "local_xml_index"
        if self.config.recon_dir and (self.config.recon_dir / "schema_dictionary.json").exists():
            d = _load_json_cached(str(self.config.recon_dir / "schema_dictionary.json"))
            return list(d.get("blocks", [])) + list(d.get("others", [])), "kb_schema_index"
        return BUILTIN_CORE_SCHEMA, "builtin_minimal"

    def lookup_schema(
        self,
        block: str | None = None,
        query: str | None = None,
        limit: int = 30,
    ) -> dict[str, Any]:
        all_entries, source = self._load_schema_entries()
        b_norm = re.sub(r"[^a-z0-9]", "", (block or "").lower())
        q_low = (query or "").strip().lower()

        matched_targets: list[dict[str, Any]] = []
        matched_vars: list[dict[str, Any]] = []

        for entry in all_entries:
            target = entry.get("target", "")
            t_norm = re.sub(r"[^a-z0-9]", "", target.lower())
            if b_norm and b_norm not in t_norm and f"block{b_norm}" != t_norm:
                continue
            feats = entry.get("features", [])
            hits = [f for f in feats if q_low in f.get("name", "").lower()] if q_low else feats
            if hits or (b_norm and not q_low):
                matched_targets.append(
                    {"target": target, "total_features": entry.get("n_features", len(feats)), "matched_count": len(hits)}
                )
                for f in hits:
                    if len(matched_vars) < limit:
                        matched_vars.append(
                            {
                                "target": target,
                                "name": f.get("name"),
                                "type": f.get("type"),
                                "input_path_hint": rf"\Data\Blocks\<B>\Input\{f.get('name')}" if target.startswith("Block") else "",
                                "output_path_hint": rf"\Data\Blocks\<B>\Output\{f.get('name')}" if target.startswith("Block") else "",
                            }
                        )

        return {
            "source": source,
            "block_filter": block,
            "query": query,
            "matched_targets_count": len(matched_targets),
            "matched_targets": matched_targets[:15],
            "returned_variables": len(matched_vars),
            "variables": matched_vars,
            "hint": "Run `aspen-cli init-index` on a machine with Aspen Plus installed to index all local Engine\\Dat\\*.xml variables."
            if source == "builtin_minimal"
            else "",
        }

    def get_block_recipe(
        self,
        block_type: str | None = None,
        status: str | None = None,
        query: str | None = None,
        limit: int = 25,
    ) -> dict[str, Any]:
        bt_up = (block_type or "").strip().upper()
        st_up = (status or "").strip().upper()
        q_low = (query or "").strip().lower()

        # Merge optional external 74-block index if user configured ASPEN_KB_ROOT
        if self.config.recon_dir and (self.config.recon_dir / "block_sentence_coverage.json").exists():
            data = _load_json_cached(str(self.config.recon_dir / "block_sentence_coverage.json"))
            catalog = data.get("catalogByFrequency", [])
            results: list[dict[str, Any]] = []
            for item in catalog:
                bname = str(item.get("blockType", "")).upper()
                bstat = str(item.get("status", "")).upper()
                if bt_up and bname != bt_up and bt_up not in bname:
                    continue
                if st_up and bstat != st_up:
                    continue
                if q_low and q_low not in json.dumps(item, ensure_ascii=False).lower():
                    continue
                rec = dict(item)
                if bname in VERIFIED_BLOCK_SNIPPETS:
                    rec["verified_snippet"] = VERIFIED_BLOCK_SNIPPETS[bname]["snippet"]
                    rec["ports"] = VERIFIED_BLOCK_SNIPPETS[bname]["ports"]
                results.append(rec)
                if len(results) >= limit:
                    break
            return {"source": "kb_74_blocks", "total_block_types": len(catalog), "returned": len(results), "blocks": results}

        # Standalone built-in 25 core verified/harvested blocks
        results = []
        for bname, info in VERIFIED_BLOCK_SNIPPETS.items():
            if bt_up and bname != bt_up and bt_up not in bname:
                continue
            if st_up and info["status"] != st_up:
                continue
            if q_low and q_low not in f"{bname} {info['snippet']}".lower():
                continue
            results.append(
                {
                    "blockType": bname,
                    "status": info["status"],
                    "ports": info["ports"],
                    "verified_snippet": info["snippet"],
                }
            )
            if len(results) >= limit:
                break
        return {
            "source": "builtin_25_core_blocks",
            "total_block_types": len(VERIFIED_BLOCK_SNIPPETS),
            "returned": len(results),
            "blocks": results,
        }

    def lookup_kop(
        self,
        model: str | None = None,
        query: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        decoded = dict(BUILTIN_KOP_MODELS)
        source = "builtin_core"
        if self.config.recon_dir and (self.config.recon_dir / "pitzer_kop_disasm.json").exists():
            data = _load_json_cached(str(self.config.recon_dir / "pitzer_kop_disasm.json"))
            kb_models = data.get("helpOptionCodes", {}).get("helpDecodedModels", {})
            if kb_models:
                decoded.update(kb_models)
                source = "kb_kop_dict"

        m_up = (model or "").strip().upper()
        q_low = (query or "").strip().lower()
        matches: dict[str, Any] = {}
        for mname, slots in decoded.items():
            if m_up and m_up not in mname.upper():
                continue
            if q_low and q_low not in json.dumps({mname: slots}, ensure_ascii=False).lower():
                continue
            matches[mname] = slots
            if len(matches) >= limit:
                break
        return {
            "source": source,
            "total_decoded_models": len(decoded),
            "returned": len(matches),
            "models": matches,
            "com_tree_hint": r"\Data\Properties\Property Methods\<OPSET>\Input\OPCODE\#<slot>",
        }

    def search_help(
        self,
        query: str,
        subsystem: str | None = None,
        limit: int = 10,
        examples_only: bool = False,
    ) -> dict[str, Any]:
        db_path = self.config.help_db_path
        if db_path is None or not db_path.exists():
            return {
                "available": False,
                "query": query,
                "count": 0,
                "results": [],
                "message": (
                    "No local Help FTS5 index configured. Set ASPEN_HELP_DB to a locally extracted "
                    "SQLite FTS5 help database (proprietary help content is not distributed in this repository)."
                ),
            }
        hq = self.bridge.load_optional_script("help_query_72", "72_query_aspen_help.py")
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            if hq is not None:
                rows = hq.cmd_examples(conn, query, limit=limit) if examples_only else hq.cmd_search(conn, query, subsystem=subsystem, limit=limit)
            else:
                safe_q = " ".join(f'"{w.replace(chr(34), "")}"' for w in query.split() if w)
                rows = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT t.subsystem, t.title, t.md_path, snippet(topics_fts, 4, '[', ']', '...', 24) AS snippet "
                        "FROM topics_fts JOIN topics t ON t.id = topics_fts.rowid WHERE topics_fts MATCH ? LIMIT ?",
                        (safe_q, limit),
                    ).fetchall()
                ]
            return {"available": True, "query": query, "count": len(rows), "results": rows}
        finally:
            conn.close()

    def read_help_topic(self, topic_path: str, max_chars: int = 6000) -> dict[str, Any]:
        db_path = self.config.help_db_path
        if db_path is None or not db_path.exists():
            return {"found": False, "topic": topic_path, "error": "Local Help FTS5 database not configured."}
        hq = self.bridge.load_optional_script("help_query_72", "72_query_aspen_help.py")
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            if hq is not None:
                res = hq.cmd_topic(conn, topic_path)
            else:
                row = conn.execute("SELECT subsystem, title, md_path, body_text FROM topics WHERE md_path = ?", (topic_path,)).fetchone()
                res = dict(row) if row else None
            if res is None:
                return {"found": False, "topic": topic_path, "error": "Topic not found"}
            content = res.get("markdown") or res.get("body_text") or ""
            return {
                "found": True,
                "subsystem": res.get("subsystem"),
                "title": res.get("title"),
                "md_path": res.get("md_path"),
                "truncated": len(content) > max_chars,
                "content": content[:max_chars],
            }
        finally:
            conn.close()

    def lookup_components(self, names: list[str]) -> dict[str, Any]:
        """Resolve species names/formulas into <=8-char Aspen CIDs, databank names, and property warnings."""
        cleaned = [n.strip() for n in names if n and n.strip()]
        if not cleaned:
            return {"source": "builtin", "count": 0, "found_count": 0, "components": []}

        # Optional external LocalDB plugin if user explicitly configured ASPEN_KB_ROOT
        ext_pdb = self.bridge.load_optional_script("prop_db_client", "prop_db_client.py")
        if ext_pdb is not None:
            try:
                snap = ext_pdb.LocalDbClient.query_snapshot(cleaned, dbs=ext_pdb.ALL_SQL_DBS, decrypt_pure=True, decrypt_binary=False)
                return self._format_external_comp_snap(cleaned, snap, ext_pdb.ALL_SQL_DBS)
            except Exception:
                pass

        # Standalone Clean-Room built-in handbook resolution
        records: list[dict[str, Any]] = []
        for raw in cleaned:
            up = raw.upper()
            hit = BUILTIN_COMPONENTS.get(up)
            if hit is None:
                # Try matching by CASRN or databank name
                for info in BUILTIN_COMPONENTS.values():
                    if up in (str(info.get("name", "")).upper(), str(info.get("casrn", "")).upper(), str(info.get("alias", "")).upper()):
                        hit = info
                        break
            cid = _suggest_cid(raw if len(raw) <= 8 else (hit["alias"] if hit else raw))
            warnings: list[str] = []
            if len(raw) > 8:
                warnings.append(f"Input '{raw}' exceeds 8 chars (>9 rejected, 9 truncated in reports); use CID '{cid}'.")
            if hit is None:
                records.append(
                    {
                        "query": raw,
                        "found": False,
                        "suggested_cid": cid,
                        "inp_line": f"    {cid} {up}",
                        "warnings": warnings + ["Not in built-in 30-species handbook; verify databank name inside Aspen Plus."],
                    }
                )
            else:
                records.append(
                    {
                        "query": raw,
                        "found": True,
                        "source": "builtin_handbook",
                        "databank_name": hit["name"],
                        "alias": hit["alias"],
                        "casrn": hit["casrn"],
                        "suggested_cid": cid,
                        "inp_line": f"    {cid} {hit['name']}",
                        "is_ion": bool(hit.get("is_ion", False)),
                        "pure_properties": {k: hit[k] for k in ("MW", "TB", "TC", "PC", "CHARGE") if k in hit},
                        "warnings": warnings,
                    }
                )
        return {
            "source": "builtin_handbook",
            "count": len(records),
            "found_count": sum(1 for r in records if r["found"]),
            "components": records,
        }

    def _format_external_comp_snap(self, cleaned: list[str], snap: dict[str, Any], dbs: tuple[str, ...]) -> dict[str, Any]:
        db_map = snap.get("dbs", {})
        records: list[dict[str, Any]] = []
        for raw_name in cleaned:
            raw_up = raw_name.upper()
            best_canon = None
            best_pure_raw: dict[str, Any] = {}
            best_db = None
            all_dbs: list[str] = []
            for dbn in dbs:
                de = db_map.get(dbn, {})
                cmap = de.get("compMap", {}) or {}
                cid_num = cmap.get(raw_name, cmap.get(raw_up))
                if cid_num is not None:
                    all_dbs.append(dbn)
                    if best_canon is None:
                        ck = str(cid_num)
                        best_canon = (de.get("canonNames", {}) or {}).get(ck) or {}
                        best_pure_raw = (de.get("pure", {}) or {}).get(ck) or {}
                        best_db = dbn
            if best_canon is None:
                records.append({"query": raw_name, "found": False, "suggested_cid": _suggest_cid(raw_name), "warnings": ["Not found in external KB databanks."]})
                continue
            pure = {
                pk: best_pure_raw[pk]["values"][0]
                for pk in ("MW", "TB", "TC", "PC", "OMEGA", "CHARGE", "DHFORM", "DHSFRM")
                if isinstance(best_pure_raw.get(pk), dict) and best_pure_raw[pk].get("values")
            }
            db_name = best_canon.get("NAME") or raw_up
            alias = best_canon.get("ALIAS") or db_name
            cid = _suggest_cid(raw_name if len(raw_name) <= 8 else alias)
            records.append(
                {
                    "query": raw_name,
                    "found": True,
                    "primary_db": best_db,
                    "found_in_dbs": all_dbs,
                    "databank_name": db_name,
                    "alias": alias,
                    "casrn": best_canon.get("CASRN"),
                    "suggested_cid": cid,
                    "inp_line": f"    {cid} {db_name}",
                    "is_ion": bool(pure.get("CHARGE") not in (None, 0, 0.0) or re.search(r"[+-]\d*$", str(alias))),
                    "pure_properties": pure,
                    "warnings": [],
                }
            )
        return {"source": "external_kb_plugin", "count": len(records), "found_count": sum(1 for r in records if r["found"]), "components": records}

    def list_templates(self) -> dict[str, Any]:
        examples_dir = self.config.project_root / "examples"
        examples = [
            {"name": p.name, "ext": p.suffix.lower(), "size_bytes": p.stat().st_size, "path": str(p)}
            for p in sorted(examples_dir.iterdir())
            if p.is_file()
        ] if examples_dir.exists() else []
        kb_templates = []
        if self.config.templates_dir and self.config.templates_dir.exists():
            kb_templates = [
                {"name": p.name, "ext": p.suffix.lower(), "size_bytes": p.stat().st_size, "path": str(p)}
                for p in sorted(self.config.templates_dir.iterdir())
                if p.is_file()
            ]
        return {"builtin_examples": examples, "optional_kb_templates": kb_templates}

    def check_dead_ends(self, text_or_plan: str) -> DeadEndReport:
        hits: list[DeadEndHit] = []
        for rule in DEAD_END_RULES:
            m = re.search(rule["pattern"], text_or_plan, re.I | re.S)
            if m:
                hits.append(
                    DeadEndHit(
                        id=rule["id"],
                        name=rule["name"],
                        matched_pattern=m.group(0)[:80],
                        why_dead=rule["why_dead"],
                        recommended_alternative=rule["recommended_alternative"],
                    )
                )
        reminders: list[str] = []
        if re.search(r"IN-UNITS\s+ENG", text_or_plan, re.I):
            reminders.append("Avoid IN-UNITS ENG (bare TEMP interpreted as degF); prefer IN-UNITS MET or SI.")
        if re.search(r"\b(BLOCK|STREAM|SENSITIVITY)\s+[A-Z0-9-]*_[A-Z0-9_-]*", text_or_plan, re.I):
            reminders.append("BLOCK/STREAM/SENSITIVITY IDs must not contain underscores '_'; use hyphens '-'.")
        if re.search(r"\bNOASPENPCD\b", text_or_plan, re.I) and not re.search(r"\b(BPVAL|PPVAL)\b", text_or_plan, re.I):
            reminders.append("NOASPENPCD disables automatic databank BIP lookup; ensure required binary parameters are supplied.")
        return DeadEndReport(clean=(len(hits) == 0), hit_count=len(hits), hits=hits, iron_rule_reminders=reminders)
