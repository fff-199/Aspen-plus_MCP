# Aspen Plus `.inp` Sentence Cookbook (Clean-Room Reference)

> Concise, verified `.inp` syntax patterns for unattended Aspen Plus automation.
> All examples are original clean-room templates with zero proprietary databank dumps.

## 1. Standard File Skeleton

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
- **IDs**: Use uppercase ASCII with hyphens `-` (never underscores `_`). Keep component IDs `<= 8` characters to avoid report truncation and parser rejection.
- **Units**: Always specify `IN-UNITS MET` or `IN-UNITS SI`. Avoid `IN-UNITS ENG` (bare temperatures are parsed as degF, easily flashing liquid feeds).
- **Databanks**: Match the local Aspen version (`APV110 PURE37` .. `APV145 PURE40`). Avoid trailing `/ NOASPENPCD` unless you supply explicit `PROP-DATA` binary parameters or `ESTIMATE` lines.
- **Topology**: A single stream cannot feed two blocks directly; insert an `FSPLIT` or `DUPL`.
- **Section order**: Place `REACTIONS` sections near the end before the terminating `;`.
- **Continuation lines**: End long lines with `&` separated by whitespace.

## 2. Stream Substream Variants

| Regime | `DEF-STREAMS` | Stream Example |
|---|---|---|
| Conventional fluids | `DEF-STREAMS CONVEN ALL` | `SUBSTREAM MIXED TEMP=80 PRES=1.013 MOLE-FLOW=100` + `MOLE-FRAC A 0.5 / B 0.5` |
| Component-wise flows | `DEF-STREAMS CONVEN ALL` | `MOLE-FLOW H2O 50.0 / MEOH 25.0` |
| Conventional + PSD solids | `DEF-STREAMS MIXCIPSD ALL` | Add `SUBSTREAM CIPSD TEMP=25 PRES=1.013 MASS-FLOW=100` + `PSD ...` |
| Nonconventional solids (coal/biomass) | `DEF-STREAMS MCINCPSD ALL` | Add `SUBSTREAM NCPSD ...` + `COMP-ATTR ... PROXANAL / ULTANAL / SULFANAL` |

## 3. Core Unit Block Patterns

- **`MIXER`**: `PARAM PRES=1.013`
- **`FSPLIT`**: `FRAC OUT1 0.1` (remaining outlet closes automatically)
- **`HEATER` / `FLASH2`**: `PARAM TEMP=80 PRES=1.013` (or `VFRAC=0.0` / `DUTY=...`)
- **`PUMP`**: `PARAM PRES=5.0 EFF=0.75`
- **`COMPR`**: `PARAM TYPE=ISENTROPIC PRES=5.0 SEFF=0.78`
- **`HEATX`**: `PARAM DELT-COLD=10.0 CALC-TYPE=DESIGN CALC-METHOD=SHORTCUT` + `FEEDS HOT=H1 COLD=C1` + `OUTLETS-HOT H2` + `OUTLETS-COLD C2`
- **`DECANTER`**: `PARAM TEMP=40 PRES=1.013 L2-COMPS=H2O` (requires `NRTL` or `UNIQUAC`, never `WILSON`)
- **`RADFRAC`**: `PARAM NSTAGE=20` + `COL-CONFIG CONDENSER=TOTAL` (omit `REBOILER=KETTLE`) + `FEEDS` + `PRODUCTS` + `P-SPEC` + `COL-SPECS`
- **`RSTOIC`**: `PARAM TEMP=95 PRES=1.013` + `STOIC 1 MIXED A -1 / B 1` + `CONV 1 MIXED A 0.85`
- **`RCSTR`**: `PARAM TEMP=80 PRES=2.0 VOL=5.0` + `REACTIONS RXN-IDS=R-1` (set liquid phase via COM: `\Data\Blocks\<B>\Input\PHASE = 'L'`)
- **`RPLUG`**: `PARAM TYPE=ISOTHERMAL LENGTH=5.0 DIAM=0.5 PRES=2.0 TEMP=250 NPOINT=20` + `REACTIONS RXN-IDS=R-1`
- **`RGIBBS`**: `PARAM TEMP=700 PRES=1.013` + `PROD H2 / CO / CO2 / H2O / CH4`

## 4. Kinetics & Inline Unit Tags

Always attach explicit `<unit>` tags on activation energy (`ACT-ENERGY`) and reference temperature (`T-REF`) under `IN-UNITS MET` (where bare `ACT-ENERGY` defaults to `kcal/mol`, not `J/kmol`):

```aspen
REACTIONS R-1 POWERLAW
    REAC-DATA 1
    RATE-CON 1 PRE-EXP=100000 ACT-ENERGY=50000 <kJ/mol> T-REF=353.15 <K>
    STOIC 1 MIXED ETHANOL -1 / HOAC -1 / ETAC 1 / H2O 1
    POWLAW-EXP 1 MIXED ETHANOL 1 / HOAC 1
```

## 5. `DEFINE` Variable References (Shared Across Analysis & Calculator Blocks)

- **Component flow / fraction**: `MOLE-FLOW|MASS-FLOW|MOLE-FRAC|MASS-FRAC STREAM=<S> COMPONENT=<C>`
- **Stream scalar**: `STREAM-VAR STREAM=<S> SUBSTREAM=MIXED VARIABLE=MOLE-FLOW|MASS-FLOW|TEMP|PRES`
- **Block variable**: `BLOCK-VAR BLOCK=<B> SENTENCE=<SENTENCE> VARIABLE=<VAR> [ID1=<KEY>]`

## 6. Property Data Overrides & COM-Only Fields

- **Pure-component enthalpy override**:
  ```aspen
  PROP-DATA USRDEF
      IN-UNITS MET MOLE-ENTHALP='kcal/mol'
      PROP-LIST DHFORM
      PVAL COMP1 -120.5
  ```
- **Binary interaction parameter (`BPVAL`)**: Supply forward and reverse rows (`BPVAL C1 C2 ...` and `BPVAL C2 C1 ...`) with explicit temperature bounds.
- **UNIFAC BIP estimation**: Plain `ESTIMATE ALL` does not estimate missing NRTL pairs automatically; write explicit `ESTIMATE` entries or omit `/ NOASPENPCD` to load licensed databanks.
- **COM-only writes (never hand-hack in `.inp`)**:
  - Liquid-phase `RCSTR`: `\Data\Blocks\<B>\Input\PHASE = 'L'`
  - Reaction concentration basis: `\Data\Reactions\Reactions\<R>\Input\R_D_CBASIS\<n> = 'MASSFRAC'`
  - Pitzer ternary `GMPTPS`: insert via COM `\Data\Properties\Parameters\Electrolyte Pair\GMPTPS-1\Input\...\GMPTPS` using `.Elements.InsertRow(0, 0)`
  - Property method `KOP` overrides: `\Data\Properties\Property Methods\<OPSET>\Input\OPCODE\#<slot>`
