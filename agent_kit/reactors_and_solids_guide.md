# Reactors, Kinetics & Solids/PSD Modeling Guide

> Clean-room engineering guidelines for the Aspen Plus reactor family (`RSTOIC`, `RYIELD`,
> `REQUIL`, `RGIBBS`, `RCSTR`, `RPLUG`, `RBATCH`) and solids / particle-size-distribution flowsheets.

## 1. Selecting the Right Reactor Model

| Block | Required Information | Best Use Case | Key Pitfall |
|---|---|---|---|
| `RSTOIC` | Stoichiometry + fractional conversion | Known conversion screening & mass/heat balance | Unbalanced `STOIC` fails COM 2041 parse |
| `RYIELD` | Product mass/mole yield distribution | Complex feedstocks (coal/biomass pyrolysis) without known stoichiometry | Does not automatically enforce element conservation—verify via `aspen_balance_verify` |
| `REQUIL` | Reaction stoichiometry + equilibrium `K_eq` / `T_approach` | Fast reversible reactions reaching equilibrium | Check `T_approach` signs and phase specification |
| `RGIBBS` | Product species list (no reaction equations needed) | High-T gasification, reforming, combustion, multi-reaction equilibrium | **Dead-End #8**: Never check total-mole balance; always verify **element/atom** + **mass** balance |
| `RCSTR` | Volume / residence time + kinetic rate law (`REACTIONS`) | Well-mixed liquid/slurry reactors, polymerization, neutralization | Liquid-phase `RCSTR` requires COM `PHASE='L'` patch; wrong phase causes zero reaction rate |
| `RPLUG` | Tube length, diameter, heat-transfer mode + kinetics | Catalytic fixed-bed & tubular reactors | Verify `BED-VOIDAGE` in `(0, 1)` for Ergun pressure drop; check catalyst loading `CATWT` |
| `RBATCH` | Charge, stop criteria + kinetics | Batch/semi-batch specialty chemical synthesis | Specify clear stop criteria (time, conversion, temperature) |

## 2. Kinetic Rate Laws & Silent Failure Traps

1. **Activation energy unit trap (`Ea/(R*T) > 80.59` exponential underflow)**:
   - Under `IN-UNITS MET`, bare `ACT-ENERGY` defaults to **`kcal/mol`**, whereas SI literature often reports **`J/kmol`** (factor of `4.184e6` difference) or **`kJ/mol`** (`4.184` difference).
   - Entering `50000000` (meaning `50 MJ/kmol`) without a unit tag under `MET` produces `Ea/(R*T) >> 80.59`, making `exp(-Ea/RT)` underflow to zero (`PER_ERROR = 0`, zero conversion!).
   - **Rule**: Always write inline unit tags in `.inp` (`ACT-ENERGY=50000 <kJ/mol>` or `ACT-ENERGY=50000000 <J/kmol>`) and set `act_energy_unit` in Flowsheet IR.
2. **Liquid-phase `RCSTR` phase specification**:
   - Do not write invalid `SPEC-PHASE` keywords in `.inp`. Apply COM patch `\Data\Blocks\<B>\Input\PHASE = 'L'` after loading, and confirm outlet `VFRAC_OUT` is liquid.
3. **Concentration basis (`R_D_CBASIS`)**:
   - Verify whether published kinetic pre-exponential factors use `MOLARITY` (`kmol/m3`), `MASSFRAC`, `MOLEFRAC`, or `PARTIAL-PRES`. Apply COM patch `\Data\Reactions\Reactions\<R>\Input\R_D_CBASIS\<n>` when changing basis.
4. **Complex `LHHW` kinetics (Dead-End #9)**:
   - Never perform naive text find-and-replace on multi-table `LHHW` `DFORCE`/`ADSORP`/`REAC-ACT` sections. Start from a verified template, prune unwanted reactions verbatim (`aspen_template_prune`), and update numeric constants via COM tree writes.
5. **Mandatory reactive closure check**:
   - Run `aspen_balance_verify` after every reactive solve to confirm **mass balance (< 0.1%)**, **element/atom balance (< 0.5%)**, and **SI energy balance (< 2.0%)**.

## 3. Solids, PSD & Nonconventional (`NC`/`NCPSD`) Flowsheets

### Stream Class Selection (`DEF-STREAMS`)
- Conventional fluid only: `CONVEN`
- Fluid + conventional inert solids (no PSD): `MIXCISLD`
- Fluid + conventional solids with PSD: `MIXCIPSD`
- Fluid + nonconventional solids (coal/biomass/sludge) with PSD: `MIXNCPSD`
- Fluid + both conventional and nonconventional PSD solids: `MCINCPSD`
- **Common trap**: Declaring `SUBSTREAM CIPSD` or `NCPSD` under `DEF-STREAMS CONVEN ALL` causes parse errors or silently drops solid streams.

### Mandatory Solids / PSD Preflight Checks
1. **PSD weight fractions**: Interval mass fractions in every `PSD` specification must sum to **1.000** (within tolerance).
2. **Nonconventional attributes (`ULTANAL` / `PROXANAL`)**: Ultimate analysis percentages (`C`, `H`, `N`, `Cl`, `S`, `O`, `Ash`) must sum to **100%** (dry basis); provide `HCOALGEN` / `DCOALIGT` (or equivalent property models) for enthalpy and density.
3. **Equipment physical envelopes**:
   - **`CRUSHER`**: Closed-side setting must be strictly smaller than open-side setting (`CSS < OSS`).
   - **`FLUIDBED`**: Attach `REACTIONS RXN-ID=<R>` explicitly when reactive fluidization is intended; verify superficial gas velocity lies between minimum fluidization velocity `u_mf` and terminal entrainment velocity `u_t`.
   - **`DRYER`**: Critical moisture content must exceed equilibrium moisture content (`CRIT-MOIST > EQ-MOIST`).
   - **`CFUGE` (Centrifuge)**: Cake porosity must lie within the physically valid envelope `[0.24, 0.95]`.
   - **`CYCLONE`**: Check inlet gas velocity to avoid saltation (too low) or re-entrainment / excessive pressure drop (too high).
