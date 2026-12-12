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
from .handbook import PUBLIC_SPECIES_HANDBOOK, PUBLIC_SPECIES_COUNT
from .indexer import build_local_help_index, build_local_schema_index

# Built-in Clean-Room .inp recipes for 60 standard Aspen Plus unit operations
VERIFIED_BLOCK_SNIPPETS: dict[str, dict[str, Any]] = {
    # --- Mixers, Splitters & Stream Manipulators (8) ---
    "MIXER": {"status": "VERIFIED", "snippet": "BLOCK M1 MIXER\n    PARAM PRES=1.013", "ports": "IN=F1 F2 / OUT=P1"},
    "FSPLIT": {"status": "VERIFIED", "snippet": "BLOCK SP1 FSPLIT\n    FRAC PURGE 0.05", "ports": "IN=F1 / OUT=PURGE RECYCLE"},
    "SSPLIT": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK SS1 SSPLIT\n    FRAC MIXED S-OVER 0.5\n    FRAC CISOLID S-OVER 0.95", "ports": "IN=F1 / OUT=S-OVER S-UNDER"},
    "DUPL": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK D1 DUPL", "ports": "IN=F1 / OUT=COPY1 COPY2"},
    "MULT": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK ML1 MULT\n    PARAM FACTOR=2.0", "ports": "IN=F1 / OUT=P1"},
    "CLCHNG": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK CC1 CLCHNG\n    SUBSTREAM-MAP MIXED MIXED", "ports": "IN=F1 / OUT=P1"},
    "TRANSFER": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK TR1 TRANSFER\n    SET-STREAM DEST=S2", "ports": "IN=S1 / OUT=S2"},
    "BALANCE": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK BAL1 BALANCE\n    BALANCE-TYPE MASS", "ports": "IN=F1 / OUT=P1"},
    # --- Separators, Flash & Columns (13) ---
    "FLASH2": {"status": "VERIFIED", "snippet": "BLOCK F1 FLASH2\n    PARAM TEMP=80 PRES=1.013", "ports": "IN=F1 / OUT=V1 L1"},
    "FLASH3": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK F3 FLASH3\n    PARAM TEMP=40 PRES=1.013 KEY-COMP=H2O", "ports": "IN=F1 / OUT=V1 L1 L2"},
    "DECANTER": {"status": "HARVESTED", "snippet": "BLOCK D1 DECANTER\n    PARAM TEMP=40 PRES=1.013 L2-COMPS=H2O", "ports": "IN=F1 / OUT=L1 L2"},
    "SEP": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK S1 SEP\n    FRAC STREAM=TOP SUBSTREAM=MIXED COMPS=BENZENE FRACS=0.99", "ports": "IN=F1 / OUT=TOP BOT"},
    "SEP2": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK S2 SEP2\n    FRAC STREAM=TOP SUBSTREAM=MIXED COMPS=BENZENE FRACS=0.99", "ports": "IN=F1 / OUT=TOP BOT"},
    "DSTWU": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK DS1 DSTWU\n    PARAM LIGHTKEY=BENZENE RECOVL=0.99 HEAVYKEY=TOLUENE RECOVH=0.01 PTOP=1.013 PBOT=1.05 RR=-1.3", "ports": "IN=FEED / OUT=DIST BTM"},
    "DISTL": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK DL1 DISTL\n    PARAM NSTAGE=15 FEED-STAGE=8 RR=2.0 D:F=0.5 PTOP=1.013 PBOT=1.05", "ports": "IN=FEED / OUT=DIST BTM"},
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
    "EXTRACT": {"status": "HARVESTED", "snippet": "BLOCK EX1 EXTRACT\n    PARAM NSTAGE=6\n    FEEDS FEED 1 / SOLV 6\n    PRODUCTS RAFF 6 L1 / EXTR 1 L2", "ports": "IN=FEED SOLV / OUT=RAFF EXTR"},
    "PETROFRAC": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK PF1 PETROFRAC\n    PARAM NSTAGE=25\n    COL-CONFIG CONDENSER=PARTIAL-V-L\n    FEEDS CRUDE 22\n    PRODUCTS OVHD 1 V / BTM 25 L\n    P-SPEC 1 1.5", "ports": "IN=CRUDE / OUT=OVHD BTM"},
    "MULTIFRAC": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK MF1 MULTIFRAC\n    COLUMN C1 NSTAGE=15 CONDENSER=TOTAL\n    FEEDS C1 FEED 8\n    PRODUCTS C1 DIST 1 L / C1 BTM 15 L", "ports": "IN=FEED / OUT=DIST BTM"},
    "SCFRAC": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK SC1 SCFRAC\n    PARAM NSTAGE=10 PTOP=1.013", "ports": "IN=FEED / OUT=DIST BTM"},
    "BATCHFRAC": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK BF1 BATCHFRAC\n    PARAM NSTAGE=10\n    COL-CONFIG CONDENSER=TOTAL\n    P-SPEC 1 1.013", "ports": "IN=CHARGE / OUT=DIST"},
    # --- Heat Exchangers (5) ---
    "HEATER": {"status": "VERIFIED", "snippet": "BLOCK H1 HEATER\n    PARAM TEMP=95 PRES=1.013", "ports": "IN=F1 / OUT=P1"},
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
    "MHEATX": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK MH1 MHEATX\n    HOT-SIDE IN=H1 OUT=H2 TEMP=60\n    COLD-SIDE IN=C1 OUT=C2", "ports": "IN=H1 C1 / OUT=H2 C2"},
    "HXFLUX": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK HF1 HXFLUX\n    PARAM U=500.0 AREA=10.0", "ports": "IN=Q-IN / OUT=Q-OUT"},
    "HETRAN": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK HT1 HETRAN\n    PARAM CALC-TYPE=SIMULATION", "ports": "IN=H-IN C-IN / OUT=H-OUT C-OUT"},
    # --- Reactors (8) ---
    "RSTOIC": {
        "status": "VERIFIED",
        "snippet": "BLOCK R1 RSTOIC\n    PARAM TEMP=95 PRES=1.013\n    STOIC 1 MIXED A -1. / B 1.\n    CONV 1 MIXED A 0.85",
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
    "RGIBBS": {
        "status": "VERIFIED",
        "snippet": "BLOCK RG1 RGIBBS\n    PARAM PRES=1.013 TEMP=700\n    PROD H2 / CO / CO2 / H2O / CH4\n; Verify mass balance via ELEMENT/ATOM conservation, not total moles.",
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
    "RBATCH": {
        "status": "VERIFIED",
        "snippet": "BLOCK RB1 RBATCH\n    PARAM TEMP=80 PRES=1.013\n    REACTIONS RXN-IDS=R-1",
        "ports": "IN=F1 / OUT=P1",
    },
    "ELECTROLYZER": {
        "status": "CLEANROOM_SYNTAX",
        "snippet": "BLOCK EL1 ELECTROLYZER\n    PARAM TEMP=70 PRES=1.013 CURRENT=1000.0",
        "ports": "IN=ANODE-IN CATHODE-IN / OUT=ANODE-OUT CATHODE-OUT",
    },
    # --- Pressure Changers & Piping (6) ---
    "PUMP": {"status": "VERIFIED", "snippet": "BLOCK P1 PUMP\n    PARAM PRES=5.0 EFF=0.75", "ports": "IN=F1 / OUT=P1"},
    "COMPR": {"status": "HARVESTED", "snippet": "BLOCK K1 COMPR\n    PARAM TYPE=ISENTROPIC PRES=5.0 SEFF=0.78", "ports": "IN=F1 / OUT=P1"},
    "MCOMPR": {"status": "HARVESTED", "snippet": "BLOCK MK1 MCOMPR\n    PARAM NSTAGE=3 TYPE=ISENTROPIC PRES=15.0", "ports": "IN=F1 / OUT=P1"},
    "VALVE": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK V1 VALVE\n    PARAM P-OUT=1.013", "ports": "IN=F1 / OUT=P1"},
    "PIPE": {"status": "HARVESTED", "snippet": "BLOCK L1 PIPE\n    PARAM LENGTH=50.0 DIAM=0.1", "ports": "IN=F1 / OUT=P1"},
    "PIPELINE": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK PL1 PIPELINE\n    SEGMENT 1 LENGTH=100.0 DIAM=0.15", "ports": "IN=F1 / OUT=P1"},
    # --- Solids, Particle & Multiphase Operations (15) ---
    "CRUSHER": {"status": "VERIFIED", "snippet": "BLOCK CR1 CRUSHER\n    PARAM TYPE=JAW CSS=0.01 OSS=0.02", "ports": "IN=S1 / OUT=S2"},
    "SCREEN": {"status": "VERIFIED", "snippet": "BLOCK SC1 SCREEN\n    PARAM OPENING=0.005 EFF=0.9", "ports": "IN=S1 / OUT=OVER UNDER"},
    "CYCLONE": {"status": "VERIFIED", "snippet": "BLOCK CY1 CYCLONE\n    PARAM DIAM=0.5", "ports": "IN=G1 / OUT=GAS SOLIDS"},
    "HYCYC": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK HC1 HYCYC\n    PARAM DIAM=0.15", "ports": "IN=SLURRY / OUT=OVERFLOW UNDERFLOW"},
    "CFUGE": {"status": "VERIFIED", "snippet": "BLOCK CF1 CFUGE\n    PARAM TYPE=PUSHER\n; Cake porosity valid envelope: [0.24, 0.95]", "ports": "IN=SLURRY / OUT=CAKE FILTRATE"},
    "FILTER": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK FL1 FILTER\n    PARAM TYPE=ROTARY-VACUUM", "ports": "IN=SLURRY / OUT=CAKE FILTRATE"},
    "SWASH": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK SW1 SWASH\n    PARAM MIXING-EFF=0.9", "ports": "IN=CAKE-IN WASH-IN / OUT=CAKE-OUT FILT-OUT"},
    "CCD": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK CD1 CCD\n    PARAM NSTAGE=4", "ports": "IN=SLURRY WASH / OUT=UNDER OVER"},
    "FABFL": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK FF1 FABFL\n    PARAM EFF=0.995", "ports": "IN=DUSTY-GAS / OUT=CLEAN-GAS DUST"},
    "ESP": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK ES1 ESP\n    PARAM EFF=0.99", "ports": "IN=DUSTY-GAS / OUT=CLEAN-GAS DUST"},
    "VSCRUB": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK VS1 VSCRUB\n    PARAM THROAT-DIAM=0.2", "ports": "IN=GAS LIQ / OUT=CLEAN-GAS SLURRY"},
    "DRYER": {"status": "VERIFIED", "snippet": "BLOCK DR1 DRYER\n    PARAM TYPE=CONVECTIVE TEMP=120", "ports": "IN=WET GAS / OUT=DRY EXHAUST"},
    "FLUIDBED": {"status": "VERIFIED", "snippet": "BLOCK FB1 FLUIDBED\n    PARAM TEMP=850 PRES=1.013\n    REACTIONS RXN-ID=R-1", "ports": "IN=GAS SOLID / OUT=OFFGAS PROD"},
    "CRYSTALLIZER": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK CRYS1 CRYSTALLIZER\n    PARAM TEMP=25 PRES=1.013", "ports": "IN=FEED / OUT=SLURRY"},
    "GRANULATOR": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK GR1 GRANULATOR\n    PARAM TEMP=60", "ports": "IN=POWDER BINDER / OUT=GRANULES"},
    # --- Hierarchy, User Models, Batch & Specialized Blocks (21 -> 76 total, covering all 74 standard Aspen blocks) ---
    "HIERARCHY": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK HSUB HIERARCHY", "ports": "IN=F1 / OUT=P1"},
    "MAKEUP": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK MU1 MAKEUP\n    PARAM TARGET-FLOW=100.0", "ports": "IN=FEED / OUT=OUT"},
    "USER": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK U1 USER\n    SUBROUTINE MODEL=MYUSR", "ports": "IN=F1 / OUT=P1"},
    "USER2": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK U2 USER2\n    SUBROUTINE MODEL=MYUSR2", "ports": "IN=F1 / OUT=P1"},
    "USER3": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK U3 USER3\n    SUBROUTINE MODEL=MYUSR3", "ports": "IN=F1 / OUT=P1"},
    "ABSBR": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK AB1 ABSBR\n    PARAM NSTAGE=10\n    FEEDS GAS 10 / LIQ 1", "ports": "IN=GAS LIQ / OUT=OFFGAS RICH"},
    "ACMMODEL": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK AM1 ACMMODEL\n    PARAM MODEL-NAME=MYACM", "ports": "IN=F1 / OUT=P1"},
    "ACMUSER3": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK AU1 ACMUSER3\n    PARAM MODEL-NAME=MYACM3", "ports": "IN=F1 / OUT=P1"},
    "AEROTRAN": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK AC1 AEROTRAN\n    PARAM CALC-TYPE=SIMULATION", "ports": "IN=PROC-IN / OUT=PROC-OUT"},
    "ANALYZER": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK AN1 ANALYZER\n    PARAM PROPERTY=MOLE-FRAC", "ports": "IN=S1 / OUT=S2"},
    "BATCHOP": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK BO1 BATCHOP\n    PARAM OP-TIME=2.0", "ports": "IN=FEED / OUT=PROD"},
    "BATCHSEP": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK BS1 BATCHSEP\n    PARAM NSTAGE=10", "ports": "IN=CHARGE / OUT=DIST"},
    "CFFILTER": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK CFF1 CFFILTER\n    PARAM FLUX=0.01", "ports": "IN=FEED / OUT=PERMEATE RETENTATE"},
    "CHARGEBAL": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK CB1 CHARGEBAL\n    PARAM ION=NA+", "ports": "IN=F1 / OUT=P1"},
    "CLASSIFIER": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK CL1 CLASSIFIER\n    PARAM CUT-SIZE=0.001", "ports": "IN=SOLIDS / OUT=FINES COARSE"},
    "CONNECT": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK CN1 CONNECT", "ports": "IN=F1 / OUT=P1"},
    "CONSEP": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK CS1 CONSEP\n    PARAM NSTAGE=10", "ports": "IN=FEED / OUT=DIST BTM"},
    "FEEDBL": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK FB0 FEEDBL\n    PARAM TEMP=25 PRES=1.013", "ports": "OUT=FEED"},
    "HTRIXIST": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK HX1 HTRIXIST\n    PARAM CALC-TYPE=SIMULATION", "ports": "IN=H-IN C-IN / OUT=H-OUT C-OUT"},
    "RATEFRAC": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK RF1 RATEFRAC\n    PARAM NSTAGE=15\n    FEEDS FEED 8\n    PRODUCTS DIST 1 L / BTM 15 L", "ports": "IN=FEED / OUT=DIST BTM"},
    "SELECTOR": {"status": "CLEANROOM_SYNTAX", "snippet": "BLOCK SEL1 SELECTOR\n    PARAM STREAM-INDEX=1", "ports": "IN=F1 F2 / OUT=P1"},
}

# Public handbook alias (150+ industrial chemicals & ions)
BUILTIN_COMPONENTS = PUBLIC_SPECIES_HANDBOOK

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
        ],
        "KOP(2)": [
            {"value": "0", "description": "Standard Debye-Huckel A_phi temperature correlation"},
            {"value": "1", "description": "Bradley-Pitzer dielectric constant / A_phi extension"},
        ],
    },
    "BK10": {
        "KOP(1)": [
            {"value": "0", "description": "Treat pseudocomponents as paraffins (default)"},
            {"value": "1", "description": "Treat pseudocomponents as aromatics"},
        ]
    },
    "GMRENON": {
        "KOP(1)": [
            {"value": "0", "description": "Standard NRTL activity coefficient model (Renon-Prausnitz)"},
            {"value": "1", "description": "NRTL with extended temperature dependence"},
        ],
        "KOP(2)": [
            {"value": "0", "description": "Use Dataset 1 (NRTL-1) binary interaction parameters"},
            {"value": "1", "description": "Use Dataset 2 (NRTL-2, often LLE-fitted) parameters"},
        ],
    },
    "GMUNIQ": {
        "KOP(1)": [
            {"value": "0", "description": "Standard UNIQUAC (Abrams-Prausnitz) combinatorial + residual terms"},
        ],
        "KOP(2)": [
            {"value": "0", "description": "Use Dataset 1 (UNIQ-1) parameters"},
            {"value": "1", "description": "Use Dataset 2 (UNIQ-2) parameters"},
        ],
    },
    "GMWILS": {
        "KOP(1)": [
            {"value": "0", "description": "Standard Wilson activity coefficient equation (VLE only; cannot split LLE)"},
        ]
    },
    "GMELC": {
        "KOP(1)": [
            {"value": "0", "description": "Symmetric reference state Electrolyte NRTL (ELECNRTL default)"},
            {"value": "1", "description": "Unsymmetric aqueous infinite-dilution reference state"},
        ],
        "KOP(2)": [
            {"value": "0", "description": "Include Born solvation term for mixed-solvent electrolyte systems"},
            {"value": "1", "description": "Omit Born term (pure aqueous solvent baseline)"},
        ],
    },
    "GMENRTL": {
        "KOP(1)": [
            {"value": "0", "description": "Unsymmetric Electrolyte NRTL (ENRTL-RK); requires ACIDGAS/GMENCC parameters"},
        ]
    },
    "GMUFAC": {
        "KOP(1)": [
            {"value": "0", "description": "Original UNIFAC VLE parameter table"},
            {"value": "1", "description": "UNIFAC LLE parameter table"},
        ]
    },
    "GMUFD": {
        "KOP(1)": [
            {"value": "0", "description": "Modified UNIFAC (Dortmund) temperature-dependent group interaction table"},
        ]
    },
    "GMUFB": {
        "KOP(1)": [
            {"value": "0", "description": "Modified UNIFAC (Lyngby) group interaction table"},
        ]
    },
    "GMCOSMO": {
        "KOP(1)": [
            {"value": "0", "description": "COSMO-SAC 2002 (Lin-Sandler) sigma-profile activity coefficient model"},
            {"value": "1", "description": "COSMO-SAC 2010 / dispersion-enhanced formulation"},
        ]
    },
    "ESPR": {
        "KOP(1)": [
            {"value": "0", "description": "Peng-Robinson EOS with standard Soave alpha function"},
            {"value": "1", "description": "Peng-Robinson EOS with Boston-Mathias supercritical alpha extrapolation"},
        ],
        "KOP(2)": [
            {"value": "0", "description": "Standard quadratic van der Waals mixing rule"},
            {"value": "1", "description": "Volume-translated Peng-Robinson liquid density correction"},
        ],
    },
    "ESPRSTD": {
        "KOP(1)": [
            {"value": "0", "description": "Standard Peng-Robinson EOS (PENG-ROB default)"},
        ]
    },
    "ESRKS": {
        "KOP(1)": [
            {"value": "0", "description": "Soave-Redlich-Kwong EOS with standard Soave alpha"},
            {"value": "1", "description": "SRK with Boston-Mathias supercritical alpha (RKS-BM)"},
        ]
    },
    "ESRKSTD": {
        "KOP(1)": [
            {"value": "0", "description": "Standard SRK EOS with Kabadi-Danner water-hydrocarbon extension option"},
        ]
    },
    "ESPSRK": {
        "KOP(1)": [
            {"value": "0", "description": "Predictive SRK (Holderbaum-Gmehling) coupling SRK EOS with UNIFAC gE"},
        ]
    },
    "ESPCSAFT": {
        "KOP(1)": [
            {"value": "0", "description": "Gross-Sadowski Perturbed-Chain SAFT EOS"},
            {"value": "1", "description": "Include polar/associating segment contributions when parameters exist"},
        ]
    },
    "ESCPA": {
        "KOP(1)": [
            {"value": "0", "description": "Cubic-Plus-Association EOS (SRK + Wertheim hydrogen-bonding term)"},
        ]
    },
    "ESHOC": {
        "KOP(1)": [
            {"value": "0", "description": "Hayden-O'Connell second virial EOS with chemical dimerization theory (carboxylic acids)"},
        ]
    },
    "ESLK": {
        "KOP(1)": [
            {"value": "0", "description": "Lee-Kesler-Plocker corresponding-states EOS for light hydrocarbons/cryogenics"},
        ]
    },
    "ESBWR": {
        "KOP(1)": [
            {"value": "0", "description": "Benedict-Webb-Rubin-Starling multi-parameter EOS for LNG / cryogenic gas"},
        ]
    },
    "STEAMNBS": {
        "KOP(1)": [
            {"value": "0", "description": "NBS/NRC 1984 steam tables (Haar-Gallagher-Kell) for pure H2O"},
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

    def init_local_help_index(
        self,
        *,
        aspen_plus_root: str | Path | None = None,
        html_dirs: list[str | Path] | None = None,
        help_files: list[str | Path] | None = None,
        examples_dir: str | Path | None = None,
        output_db_path: str | Path | None = None,
        seven_zip_path: str | Path | None = None,
        include_examples_pdf: bool = True,
    ) -> dict[str, Any]:
        return build_local_help_index(
            self.config,
            aspen_plus_root=aspen_plus_root,
            html_dirs=html_dirs,
            help_files=help_files,
            examples_dir=examples_dir,
            output_db_path=output_db_path,
            seven_zip_path=seven_zip_path,
            include_examples_pdf=include_examples_pdf,
        )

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
            "source": f"builtin_{len(VERIFIED_BLOCK_SNIPPETS)}_blocks",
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
        if self.config.local_kop_index_path.exists():
            data = _load_json_cached(str(self.config.local_kop_index_path))
            local_models = data.get("models", {})
            if local_models:
                decoded.update(local_models)
                source = "local_help_kop_index"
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
                    "No local Help FTS5 index found. Run `aspen-cli init-help` on a machine with Aspen Plus "
                    "installed, or set ASPEN_HELP_DB to a locally generated SQLite FTS5 help database "
                    "(proprietary help content is never distributed in this repository)."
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
                if not safe_q:
                    return {"available": True, "query": query, "count": 0, "results": []}
                if examples_only:
                    rows = [
                        dict(r)
                        for r in conn.execute(
                            "SELECT e.pdf_name, e.pdf_path, e.page_count, snippet(examples_fts, 2, '[', ']', '...', 24) AS snippet "
                            "FROM examples_fts JOIN examples e ON e.id = examples_fts.rowid "
                            "WHERE examples_fts MATCH ? LIMIT ?",
                            (safe_q, limit),
                        ).fetchall()
                    ]
                elif subsystem:
                    rows = [
                        dict(r)
                        for r in conn.execute(
                            "SELECT t.subsystem, t.title, t.md_path, snippet(topics_fts, 4, '[', ']', '...', 24) AS snippet "
                            "FROM topics_fts JOIN topics t ON t.id = topics_fts.rowid "
                            "WHERE topics_fts MATCH ? AND lower(t.subsystem) = lower(?) LIMIT ?",
                            (safe_q, subsystem, limit),
                        ).fetchall()
                    ]
                else:
                    rows = [
                        dict(r)
                        for r in conn.execute(
                            "SELECT t.subsystem, t.title, t.md_path, snippet(topics_fts, 4, '[', ']', '...', 24) AS snippet "
                            "FROM topics_fts JOIN topics t ON t.id = topics_fts.rowid "
                            "WHERE topics_fts MATCH ? LIMIT ?",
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
                        "warnings": warnings + [f"Not in built-in {PUBLIC_SPECIES_COUNT}-species handbook; verify databank name inside Aspen Plus."],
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
            "source": f"builtin_handbook_{PUBLIC_SPECIES_COUNT}_species",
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
