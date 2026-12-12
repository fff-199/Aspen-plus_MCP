# Aspen Plus `.inp` Sentence Cookbook (Clean-Room Reference)

> Comprehensive, verified `.inp` syntax patterns for unattended Aspen Plus automation.
> Covers file skeleton, substreams, unit blocks (basic, distillation, 3-phase VLLE, hydraulics, RateSep, reactors, solids/PSD), analysis/control blocks, reactions, `DEFINE` references, `PROP-DATA` overrides, and COM-only fields.

---

## 1. Standard File Skeleton & Hard Syntax Rules

```aspen
DYNAMICS RESULTS=ON
IN-UNITS MET PRESSURE=bar TEMPERATURE=C
DEF-STREAMS CONVEN ALL
DATABANKS 'APV140 PURE40'
PROP-SOURCES 'APV140 PURE40'

COMPONENTS
    BENZENE BENZENE
    TOLUENE TOLUENE

PROPERTIES NRTL

FLOWSHEET
    BLOCK C1 IN=FEED OUT=DIST BTM

STREAM FEED
    SUBSTREAM MIXED TEMP=95 PRES=1.01325 MOLE-FLOW=100
    MOLE-FRAC BENZENE 0.5 / TOLUENE 0.5

BLOCK C1 RADFRAC
    PARAM NSTAGE=12
    COL-CONFIG CONDENSER=TOTAL
    FEEDS FEED 6 ON-STAGE
    PRODUCTS DIST 1 L / BTM 12 L
    P-SPEC 1 1.01325
    COL-SPECS MOLE-D=48 MOLE-RR=2.5

;
```

### Non-Negotiable `.inp` Rules
1. **Header**: Include `DYNAMICS RESULTS=ON` when creating a file from scratch.
2. **Units**: Always declare `IN-UNITS MET` or `IN-UNITS SI`. Never leave `IN-UNITS ENG` (bare temperatures parse as degF, frequently flashing liquid feeds).
3. **IDs**: Uppercase ASCII with hyphens `-` (**never underscores `_`**). Keep component IDs `<= 8` characters (longer IDs truncate in `.rep` reports and can fail parsing).
4. **Databanks**: Match the installed Aspen version (`APV110 PURE37` .. `APV145 PURE40`). Do **not** leave a trailing lone `/` on `PROP-SOURCES`. Avoid `/ NOASPENPCD` unless you supply explicit `PROP-DATA` binary parameters or explicit `ESTIMATE` pairs.
5. **Topology**: One stream cannot feed two blocks directly; insert an `FSPLIT` or `DUPL`. Multi-port connections can be repeated as separate `BLOCK ...` lines inside `FLOWSHEET`.
6. **Section order**: Place `REACTIONS` paragraphs near the end, right before the terminating `;`.
7. **Continuation lines**: End wrapped lines with `&` preceded by whitespace.
8. **CAS Numbers vs. Inline `STOIC` Parse Trap**: Declaring a component by CAS number (e.g., `EB 100-41-4`) guarantees accurate pure/binary databank matching (such as UNIQUAC BIP retrieval), **but does NOT bypass `.inp` inline `STOIC` parse rejections** (`COM 2041`) for sensitive component/reaction combinations. When inline `RSTOIC` `STOIC` fails to parse, inject stoichiometry via COM (`COEF` + `COEF1` + `KEY_CID` + `KEY_SSID`) instead.

---

## 2. Stream Substream Variants

| Regime | `DEF-STREAMS` | Stream Definition |
|---|---|---|
| **Conventional fluids (mole fraction)** | `DEF-STREAMS CONVEN ALL` | `SUBSTREAM MIXED TEMP=80 PRES=1.013 MOLE-FLOW=100` + `MOLE-FRAC A 0.5 / B 0.5` |
| **Component-wise flows** | `DEF-STREAMS CONVEN ALL` | `SUBSTREAM MIXED TEMP=80 PRES=1.013` + `MOLE-FLOW H2O 50.0 / MEOH 25.0` |
| **Conventional + PSD solids** | `DEF-STREAMS MIXCIPSD ALL` | Add `SUBSTREAM CIPSD TEMP=25 PRES=1.013 MASS-FLOW=100` + `MASS-FRAC ...` + `PSD ...` (fractions sum = `1.0`) |
| **Nonconventional solids (coal/biomass)** | `DEF-STREAMS MCINCPSD ALL` | Add `SUBSTREAM NCPSD ...` + `COMP-ATTR <CID> PROXANAL (...) / ULTANAL (...) / SULFANAL (...)` + `NC-PROPS <CID> ENTHALPY=HCOALGEN DENSITY=DCOALIGT` |

---

## 3. Unit Block Syntax Reference

### 3.1 Mixers, Splitters, Heat Transfer, Pressure Changers & Separators
- **`MIXER`**: `PARAM PRES=1.013`
- **`FSPLIT`**: `FRAC OUT1 0.1` (remaining outlet closes automatically)
- **`HEATER` / `FLASH2`**: `PARAM TEMP=80 PRES=1.013` (or `VFRAC=0.0`, `DUTY=...`)
- **`FLASH3`**: `PARAM TEMP=40 PRES=1.013` (3-phase V-L1-L2 flash; requires `NRTL`/`UNIQUAC`)
- **`DECANTER`**: `PARAM TEMP=40 PRES=1.013 L2-COMPS=H2O` (requires `NRTL`/`UNIQUAC`, never `WILSON`)
- **`PUMP`**: `PARAM PRES=5.0 EFF=0.75`
- **`COMPR`**: `PARAM TYPE=ISENTROPIC PRES=5.0 SEFF=0.78`
- **`VALVE`**: `PARAM P-OUT=2.0`
- **`PIPE`**: `PARAM LENGTH=100 DIAM=0.1`
- **`HEATX`**: `PARAM DELT-COLD=10.0 CALC-TYPE=DESIGN CALC-METHOD=SHORTCUT` + `FEEDS HOT=H1 COLD=C1` + `OUTLETS-HOT H2` + `OUTLETS-COLD C2`
- **`SEP` / `SEP2`**: `FRAC STREAM=TOP SUBSTREAM=MIXED COMPS=A FRACS=0.99`
- **`EXTRACT`**: `PARAM NSTAGE=10` + `FEEDS F1 1 / SOLV 10` + `PRODUCTS EXT 1 L2 / RAF 10 L1`

### 3.2 `RADFRAC` (Basic, Design-Spec, Thermal Coupling, 3-Phase VLLE, Hydraulics, RateSep)

**Standard Column + Internal Design-Spec**:
```aspen
BLOCK C1 RADFRAC
    PARAM NSTAGE=20 ALGORITHM=STANDARD MAXOL=50
    COL-CONFIG CONDENSER=TOTAL
    FEEDS FEED 10 ON-STAGE
    PRODUCTS DIST 1 L / BTM 20 L
    P-SPEC 1 1.01325
    COL-SPECS MOLE-D=48 MOLE-RR=2.5
    SPEC 1 MASS-FRAC 0.995 COMPS=BENZENE STREAMS=DIST
    VARY 1 MOLE-RR 1.0 8.0
```
- **Critical**: Never write `REBOILER=KETTLE` (rejected with `COM 2041`; omit it for default kettle reboiler).
- **Thermally coupled columns**: Use `COL-CONFIG CONDENSER=TOTAL REBOILER=NONE` or `COL-CONFIG CONDENSER=NONE` and keep only **1** specification in `COL-SPECS` (plus heat stream `Q-IN`/`Q-OUT` in `FLOWSHEET`).

**3-Phase VLLE & Overhead Decanter**:
```aspen
BLOCK C1 RADFRAC
    PARAM NSTAGE=25 NPHASE=3 FREE-WATER=NO ALGORITHM=STANDARD
    COL-CONFIG CONDENSER=TOTAL
    FEEDS FEED 12 ON-STAGE
    PRODUCTS DIST-ORG 1 L1 / DIST-AQ 1 L2 / BTM 25 L
    P-SPEC 1 1.01325
    COL-SPECS MOLE-RR=3.0 MOLE-B=50.0
    DECANTERS 1 L1-FRAC=0.8 L2-FRAC=0.0
    L2-COMPS H2O
```
- Note: `L1-FRAC` / `L2-FRAC` specify the fraction **returned to the column** (not drawn off as distillate).

**Tray Hydraulics (`TRAY-SIZE` / `TRAY-RATE`)**:
```aspen
    TRAY-SIZE 1 2 19 SIEVE NPASS=1 TRAY-SPACE=0.6096 FLOOD-FAC=0.80
    ; or rating mode with fixed diameter:
    TRAY-RATE 1 2 19 SIEVE NPASS=1 DIAM=1.5 TRAY-SPACE=0.6096
```

**Non-Equilibrium Rate-Based (`RateSep`)**:
```aspen
    RATESEP-ENAB CALC-MODE=RIG-RATE
    RATESEP-PARA RBRXN=0.9 DISC-RATIO=5.0 RS-MAXIT=35
    SUBOBJECTS INTERNALS = P-1
    INTERNALS P-1 STAGE1=1 STAGE2=20 INTERNAL=PACKING SIZING=RATING &
        RATE-BASE=YES P-UPDATE=YES DIAM=0.427 LIQ-FILM=DISCRXN VAP-FILM=FILM &
        PACKTYPE=IMTP VENDOR=NORTON PACK-MAT=METAL PACK-SIZE="1.5-IN OR 38-MM" &
        MTRFC-CORP=ONDA-68 INTFA-CORP=ONDA-68 HOLDUP-CORP=STICHLMAIR89 &
        AREA-FACT=1.2 NLPOINTS=5 FLOW-MODEL=MIXED PACK-HT=6.1 DPMETH=WALLIS
    PACK-RATE 1 1 20 IMTP
    PACK-RATE2 1
    REPORT INT-PROFILE INT-AREA BULKRXN DIFF-COEFF MT-RATE MT-COEFF &
        HT-RATE HT-COEFF FILMRXN S-DIMLESS V-DIMLESS
```

### 3.3 Reactors & Solids Blocks
- **`RYIELD`**: `PARAM TEMP=500 PRES=1.013` + `MASS-YIELD CHAR 0.2 / GAS 0.8` (sum = `1.0`)
- **`RSTOIC`**: `PARAM TEMP=95 PRES=1.013` + `STOIC 1 MIXED A -1 / B 1` + `CONV 1 MIXED A 0.85`
- **`REQUIL`**: `PARAM TEMP=300 PRES=5.0` + `REACTIONS RXN-IDS=R-EQ`
- **`RGIBBS`**: `PARAM TEMP=700 PRES=1.013` + `PROD H2 / CO / CO2 / H2O / CH4` (check via **atom balance**)
- **`RCSTR`**: `PARAM TEMP=80 PRES=2.0 VOL=5.0` + `REACTIONS RXN-IDS=R-1` (set liquid phase via COM: `\Data\Blocks\<B>\Input\PHASE = 'L'`)
- **`RPLUG`**: `PARAM TYPE=ISOTHERMAL LENGTH=5.0 DIAM=0.5 PRES=2.0 TEMP=250 NPOINT=20` + `REACTIONS RXN-IDS=R-1` (for Ergun/LHHW, prefer `.bkp` base + COM edits)
- **`RBATCH`**: `REACTIONS RXN-IDS=R-1` + charging/stop criteria
- **`CRUSHER` / `SCREEN` / `CYCLONE` / `FLUIDBED` / `DRYER` / `CFUGE`**: Require PSD substream (`CIPSD`/`NCPSD`); enforce `CRUSHER` `CSS < OSS`, attach `REACTIONS RXN-ID` inside `FLUIDBED` if reactive, enforce `DRYER` `CRIT-MOIST > EQ-MOIST`, and keep `CFUGE` porosity in `[0.24, 0.95]`.

*(For all 76 built-in unit block skeletons—covering all 74 standard Aspen blocks plus `BALANCE` and `TRANSFER`—query `aspen_block_recipe` or `aspen-cli block <TYPE>`.)*

---

## 4. Analysis, Control & Phase Envelope Paragraphs

```aspen
SENSITIVITY SENS1
    DEFINE XB MOLE-FRAC STREAM=TOP SUBSTREAM=MIXED COMPONENT=BENZENE
    TABULATE 1 XB COL-LABEL='BENZ'
    VARY BLOCK-VAR BLOCK=C1 SENTENCE=COL-SPECS VARIABLE=MOLE-RR
    RANGE LOWER=1.5 UPPER=3.5 INCR=0.5

OPTIMIZATION OPT1
    DEFINE XB MOLE-FRAC STREAM=TOP SUBSTREAM=MIXED COMPONENT=BENZENE
    MAXIMIZE "XB"
    VARY BLOCK-VAR BLOCK=C1 SENTENCE=COL-SPECS VARIABLE=MOLE-RR
    LIMITS "1.0" "5.0"

DESIGN-SPEC DS1
    DEFINE XB MOLE-FRAC STREAM=TOP SUBSTREAM=MIXED COMPONENT=BENZENE
    SPEC "XB" TO "0.97"
    TOL-SPEC "0.0001"
    VARY BLOCK-VAR BLOCK=C1 SENTENCE=COL-SPECS VARIABLE=MOLE-RR
    LIMITS "1.0" "10.0"

CALCULATOR TCALC
    DEFINE FW STREAM-VAR STREAM=FEED SUBSTREAM=MIXED VARIABLE=MOLE-FLOW
    DEFINE HT BLOCK-VAR BLOCK=HEAT VARIABLE=TEMP SENTENCE=PARAM
F      HT = 500.0 + FW / 5.0
    READ-VARS FW
    WRITE-VARS HT

CONVERGENCE CV-1 WEGSTEIN
    TEAR RECYCLE
    PARAM MAXIT=100 TOL=1E-4

PROP-TABLE ENV1 PTENVELOPE
    MOLE-FLOW BENZENE 0.5 / TOLUENE 0.5
    ENVELOPES VFRAC=1 0.5
    TABULATE PRINT-PLOT=YES

DISABLE
    SENSITIVITY SENS1
```

---

## 5. Reactions & Explicit `<unit>` Tags

Always attach explicit `<unit>` tags on `ACT-ENERGY` and `T-REF` under `IN-UNITS MET` (bare `ACT-ENERGY` defaults to `kcal/mol`, not `J/kmol`):

```aspen
REACTIONS R-1 POWERLAW
    REAC-DATA 1
    RATE-CON 1 PRE-EXP=100000 ACT-ENERGY=50000 <kJ/mol> T-REF=353.15 <K>
    STOIC 1 MIXED ETHANOL -1 / HOAC -1 / ETAC 1 / H2O 1
    POWLAW-EXP 1 MIXED ETHANOL 1 / HOAC 1
```

For `LHHW` (stored under `REACTIONS <ID> GENERAL` with `REAC-CLASS=LHHW`, `PARAM NTERM-ADS=...`, `ADSORP-EXP`, `ADSORP-EQTER`, `ADSORP-POW`), prefer starting from a validated `.bkp` template and modifying kinetic parameters via COM rather than rewriting chemical species directly in `.inp`.

---

## 6. Property Data Overrides & COM-Only Writes

### 6.1 Pure-Component & Binary Parameter Injection
```aspen
PROP-DATA USRDEF
    IN-UNITS MET MOLE-ENTHALP='kcal/mol'
    PROP-LIST DHFORM
    PVAL COMP1 -120.5

PROP-DATA NRTL-USR
    IN-UNITS MET TEMPERATURE=C
    PROP-LIST NRTL
    BPVAL COMP1 COMP2 0.0 350.0 0.3 0.0 0.0 0.0 20.0 150.0
    BPVAL COMP2 COMP1 0.0 -120.0 0.3 0.0 0.0 0.0 20.0 150.0
```
- **UNIFAC BIP estimation**: Plain `ESTIMATE ALL` does **not** automatically estimate missing NRTL binary pairs; either omit `/ NOASPENPCD` so licensed databanks load, or supply explicit `ESTIMATE` / `PROP-DATA` entries.
- **Zonal property methods**: Multiple `PROPERTIES` blocks can coexist, and individual blocks (e.g., `RGIBBS`) can override their local property method (`PROPERTIES IDEAL FREE-WATER=STEAM-TA`).

### 6.2 COM-Only Fields (Do Not Hand-Hack in `.inp`)
| Setting | Exact COM Tree Path | Notes |
|---|---|---|
| Liquid-phase `RCSTR` | `\Data\Blocks\<B>\Input\PHASE = 'L'` | `.inp` `VALID-PHASES` fails with `COM 2041` |
| Kinetic concentration basis | `\Data\Reactions\Reactions\<R>\Input\R_D_CBASIS\<n> = 'MASSFRAC'` | Also `'MOLARITY'`, `'MOLEFRAC'`, `'PARTIALPRES'` |
| Pitzer ternary $\psi_{ijk}$ | `\Data\Properties\Parameters\Electrolyte Pair\GMPTPS-1\Input\{CID1A,CID2A,CID2B,UVALUE}\GMPTPS` | Insert row with `.Elements.InsertRow(0, 0)`; `.inp` `PPVAL`/`BPVAL` fails or drops `CID2B` |
| Property method `KOP` slot | `\Data\Properties\Property Methods\<OPSET>\Input\OPCODE\#<slot>` | Controls Henry/Poynting/electrolyte/density model variants |
| Paradigm switch (`SM`/`EO`) | `\Data\Setup\Sim-Options\Input\PARADIGM = 'EO'` | Validated live against `{'SM', 'EO'}` |
