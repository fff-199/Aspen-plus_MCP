# Thermodynamic Property Method, BIP Audit & Electrolyte Engineering Guide

> Clean-room engineering reference for first-principles property method selection,
> silent degradation traps, 6-axis electrolyte modeling (`ELECNRTL`, `ENRTL-RK`, `PITZER`, `ENRTLSAC`),
> `K-STOIC` basis discipline, and `KOP` option codes.

---

## 1. First-Principles Route Selection ($\gamma$-$\phi$ vs. $\phi$-$\phi$)

Phase equilibrium requires equal fugacity for each component across coexisting phases. Two fundamental thermodynamic routes govern Aspen Plus OptionSet families:

| Route | Vapor Fugacity | Liquid Fugacity | Primary Domain | Representative OptionSets |
|---|---|---|---|---|
| **$\gamma$-$\phi$ (Activity Coefficient)** | Ideal gas / RK / HOC / Nothnagel EOS | Activity coefficient $\gamma_i \times$ standard-state fugacity | Low–moderate pressure ($< 10\text{–}15\text{ bar}$), polar, hydrogen-bonding, azeotropes, LLE/VLLE, aqueous electrolytes | `NRTL`, `NRTL-RK`, `NRTL-HOC`, `UNIQUAC`, `UNIQ-RK`, `WILSON`, `UNIF-DMD`, `ELECNRTL`, `ENRTL-RK`, `PITZER` |
| **$\phi$-$\phi$ (Equation of State)** | Cubic / SAFT / Multi-parameter EOS | Same EOS | High pressure, supercritical fluids, hydrocarbons, syngas, LNG/cryogenics, refinery gas | `PENG-ROB`, `PR-BM`, `RK-SOAVE`, `RKS-BM`, `LK-PLOCK`, `BWRS`, `PC-SAFT`, `CPA`, `GERG-2008` |
| **EOS + $g^E$ Mixing Rules** | Cubic EOS | EOS coupled with $g^E$ mixing rule | High-pressure polar + supercritical gas mixtures | `PSRK`, `PRMHV2`, `PRWS`, `RKSWS` |
| **Dedicated / Specialty** | Dedicated | Dedicated | Pure water/steam utility cycles, polymers, solids | `STEAMNBS`, `IAPWS-95`, `SOLIDS`, `POLYNRTL`, `POLYSAFT` |

---

## 2. Executable Agent Decision Tree (Step 2 Confirmation)

```text
Q1: Does the system contain ions, electrolytes, strong/weak acids/bases, or reactive CO2/H2S capture?
  ├─ YES (aqueous solvent):
  │    ├─ General salts, acids/bases, neutralization, salting-out -> ELECNRTL (default)
  │    ├─ Amine / acid-gas capture (MEA/MDEA/PZ/NH3 + CO2/H2S)   -> ENRTL-RK (verify ACIDGAS or GMENCC!)
  │    ├─ High-salinity multi-salt brines (> 6 molal)            -> PITZER / B-PITZER
  │    ├─ Organic-salt / pharmaceutical co-precipitation         -> ENRTLSAC
  │    └─ Mandatory checklist: CHEMISTRY block + TRUE-COMPS=YES + HENRY-COMPS for CO2/H2S + K-STOIC basis check
  ├─ YES (non-aqueous electrolyte) -> Flag limited databank coverage to user
  └─ NO -> Q2
Q2: What is the dominant process regime?
  ├─ Hydrocarbons / natural gas / syngas / LNG / high pressure (> 10 bar):
  │    ├─ Standard hydrocarbons / gas processing                 -> PENG-ROB or RK-SOAVE
  │    ├─ High-T / supercritical syngas / gasification           -> PR-BM or RKS-BM
  │    ├─ Cryogenic LNG / light gas precision                    -> LK-PLOCK or BWRS (or GERG-2008)
  │    ├─ High-P polar + supercritical gas (CO2 + alcohol/water) -> PSRK / PRMHV2 / PRWS / CPA
  │    └─ Glycol (TEG/DEG) dehydration                           -> SR-POLAR
  ├─ Polar chemicals / azeotropes / LLE at low-to-moderate pressure:
  │    ├─ Carboxylic acids (acetic, formic, propionic acid)      -> NRTL-HOC or UNIQ-HOC (MANDATORY HOC!)
  │    ├─ General polar VLE or LLE/VLLE/Decanter                 -> NRTL (< 5 bar), NRTL-RK (5-15 bar), UNIQUAC
  │    ├─ Single-liquid-phase polar VLE only (no LLE risk)       -> WILSON / NRTL / UNIQUAC
  │    └─ Missing experimental BIPs (screening)                  -> UNIF-DMD (VLE) or UNIF-LL (LLE)
  ├─ Pure water / steam power & utility cycles                   -> STEAMNBS or IAPWS-95 (+ FREE-WATER=STEAMNBS)
  ├─ Solids / coal / biomass processing                          -> SOLIDS (paired with fluid method)
  └─ Near-ideal screening / close-boiling isomers                -> IDEAL
```
Always check whether every species has standard enthalpy of formation (`DHFORM` / `DHSFRM`); inject missing values via `PROP-DATA USRDEF`. Remember that multi-section flowsheets can use **zoned `PROPERTIES`** or block-level overrides (e.g., `PROPERTIES IDEAL FREE-WATER=STEAMNBS` on a high-T combustion `RGIBBS`).

---

## 3. Five Silent Physical Failure Modes (`PER_ERROR = 0` Yet Physically Wrong!)

| # | Silent Failure | Observable Symptom | Preventive Guard |
|---|---|---|---|
| **1** | **Cold `.inp` `/ NOASPENPCD` missing BIPs** | Activity coefficients collapse to $\gamma_i = 1$; azeotropes vanish (e.g., THF–water loses azeotrope completely) and LLE decanters fail to split—with `PER_ERROR = 0`! | Omit `/ NOASPENPCD` on licensed hosts so Aspen loads its databanks, or explicitly supply verified `PROP-DATA` `BPVAL` / `UNIF-DMD` screening. Always run `aspen_preflight_audit`. |
| **2** | **Missing critical constants ($T_c, P_c$) in EOS** | Missing critical constants on user-defined species silently fall back to generic defaults ($T_c \approx 500\text{ K}, P_c \approx 50\text{ bar}$), distorting densities and fugacities. | Verify `TC`, `PC`, `OMEGA` for every custom/uncommon component. |
| **3** | **Carboxylic acids without Hayden-O'Connell (`HOC`)** | Acetic/formic/propionic acids dimerize strongly in the vapor phase; ideal-gas or RK vapor models mispredict vapor composition by $>10\%$. | Always select `NRTL-HOC` or `UNIQ-HOC` for carboxylic-acid mixtures. |
| **4** | **`ENRTL-RK` without `ACIDGAS` or explicit `GMENCC`** | Short-range Chen-Evans local-composition terms vanish silently; model collapses to long-range PDH-only (in $6.5\text{ m}$ $\text{NaCl}$–$\text{H}_2\text{O}$, $\gamma_\pm^*$ collapses from $1.15 \to 0.45$ and salt precipitation disappears completely with `PER_ERROR = 0`!). | Use **`ELECNRTL`** for general aqueous salts/acids/bases; use `ENRTL-RK` only with `'APESV140 ACIDGAS'` coverage (amine/acid-gas) or explicit `GMENCC` `PPVAL` parameters. |
| **5** | **`K-STOIC` molal vs. mole-fraction basis shift** | Entering molality-basis equilibrium constants into a mole-fraction `K-STOIC` table without subtracting $\Delta\nu_{\text{solute}} \ln(55.5084)$ shifts $\text{pK}$ by $\approx 4.02$ (**~1.75 pH units error**!). | Verify `BASIS` (`MOLALITY` vs. `MOLE-FRAC`) explicitly, or leave `K-STOIC` blank so Aspen computes $K_{\text{eq}}(T)$ consistently from `DGAQFM`/`DHAQFM`/`CPAQ0`. |

---

## 4. Electrolyte Engineering Best Practices (`ELECNRTL`, `ENRTL-RK`, `PITZER`, `ENRTLSAC`)

### 4.1 `ELECNRTL` vs. `ENRTL-RK` Distinction
`ELECNRTL` and `ENRTL-RK` are **two distinct OptionSets** using different binary electrolyte pair parameter sets (`GMELCC` vs. `GMENCC`):
- **`ELECNRTL`**: Best default for general aqueous electrolytes (inorganic salts, strong/weak acids & bases, neutralization, salting-out, precipitation) because standard databanks provide broad `GMELCC` coverage.
- **`ENRTL-RK`**: Best choice for amine / acid-gas capture (`MEA`/`DEA`/`MDEA`/`PZ`/`NH3` + `CO2`/`H2S`) when backed by the acid-gas databank (`APESV140 ACIDGAS`) or explicit `GMENCC` parameters. Do not mix conflicting component aliases (`MEAH+` vs. `MEA+`) across databanks.

### 4.2 `TRUE-COMPS = YES` vs. `NO`
- Even with `TRUE-COMPS = NO`, Aspen performs internal ionic speciation equilibrium (`XTRUE`), **but writes apparent neutral molecules back into stream `MOLEFRAC` (ions reported as `0.0`)**.
- Always set **`TRUE-COMPS = YES`** whenever tracking pH, ionic strength, salting-out/crystallization, electrochemical balances, or coupling with `RateSep` mass transfer. Subscribe to `GAMMA`, `GAMUSAQ`, `PH`, `SOLINDEX`, `XTRUE`, and `FTRUE` in stream `PROP-SET` outputs.

### 4.3 Six-Axis Electrolyte Preflight Checklist
1. **E1 (Pair parameters)**: Confirm `GMELCC` (`ELECNRTL`) or `ACIDGAS`/`GMENCC` (`ENRTL-RK`) coverage; flag `/ NOASPENPCD` without explicit `PPVAL`.
2. **E2 (True speciation)**: Enable `TRUE-COMPS = YES` and confirm every species in `CHEMISTRY` is declared in `COMPONENTS`.
3. **E3 (Electroneutrality)**: Verify charge balance on every feed stream and every `DISS`/`STOIC` reaction ($\sum \nu_i z_i = 0$).
4. **E4 (Dielectric & standard Gibbs data)**: Confirm solvent dielectric data (`CPDIEC`) and ionic `DGAQFM`/`DHAQFM` when relying on automatic $K_{\text{eq}}$ computation.
5. **E5 (`K-STOIC` basis)**: Never paste molality-basis equilibrium constants into a mole-fraction `K-STOIC` table without applying the $-\Delta\nu_{\text{solute}} \ln(55.5084)$ shift.
6. **E6 (Acid gases)**: Declare `CO2`, `H2S`, `SO2` in `HENRY-COMPS` paired with `CHEMISTRY` ionic equilibria (and `RateSep` `DISCRXN` for kinetic columns).

### 4.4 High-Salinity Brines (`PITZER` / `B-PITZER`) & Multi-Salt Co-Precipitation (`ENRTLSAC`)
- **When to use `PITZER`**: Concentrated aqueous brines ($I > 6\text{ molal}$) and evaporite crystallization (e.g., $\text{NaCl}$–$\text{CaCl}_2$–$\text{H}_2\text{O}$, $\text{NaCl}$–$\text{Na}_2\text{SO}_4$–$\text{H}_2\text{O}$ transitioning between Glauber's salt $\text{Na}_2\text{SO}_4\cdot 10\text{H}_2\text{O}$ below ~32 °C and anhydrous thenardite above ~32 °C).
- **Ternary Pitzer `GMPTPS` ($\psi_{ijk}$) Dead-End #12**:
  - `.inp` `PPVAL` for 3-ion `GMPTPS` fails parsing (COM 2041), and `.inp` `BPVAL` silently drops the 3rd ion `CID2B`.
  - **Working COM workflow**: Load model via `InitFromFile2`, locate `\Data\Properties\Parameters\Electrolyte Pair\GMPTPS-1\Input\{CID1A,CID2A,CID2B,UVALUE}\GMPTPS`, call `.Elements.InsertRow(0, 0)` on `CID1A`, and assign `.Elements.Item(0).Value` across all four columns.
- **`PITZER` `KOP(1)` unsymmetrical electrostatic mixing ($E_\theta$)**:
  - `KOP(1) = 0`: Pitzer (1975) rational approximation (default).
  - `KOP(1) = 1`: Numerical quadrature integration for unsymmetrical mixing.
  - `KOP(1) = -1`: Disable unsymmetrical electrostatic mixing $E_\theta$.
  - Toggle via COM at `\Data\Properties\Property Methods\PITZER\Input\OPCODE\#1`.

---

## 5. Multi-Slot `KOP` Option Codes

Many Aspen property models expose multiple option-code slots (`KOP(1)`, `KOP(2)`, ..., up to 6–7 slots on advanced electrolyte/EOS models controlling $\alpha(T)$ functions, volume translation, dataset selection, Born terms, and reference states):
- Run `aspen_kop_lookup` for built-in core models (and run `aspen-cli init-help` on a licensed Aspen machine to locally decode the full Option Codes dictionary from your installed Aspen Help).
- Apply overrides via COM at `\Data\Properties\Property Methods\<OPSET>\Input\OPCODE\#<slot>`.

---

## 6. Classic Traps Summary

1. **Water as bulk solvent with `PENG-ROB`**: Liquid-phase polar activity is severely distorted (water-in-hydrocarbon is fine; hydrocarbon/polar-in-water needs `NRTL`/`UNIQUAC`/`ELECNRTL`/`CPA`).
2. **`WILSON` with LLE/VLLE**: Mathematically impossible to predict two liquid phases (Dead-End #10).
3. **`LLE` with `VLE`-fitted parameters**: Always verify that `DECANTER`/`EXTRACT` models use LLE-validated binary parameters (`NRTL-2` / `UNIQ-2` when VLE and LLE need distinct sets).
4. **Solids missing `DHSFRM`**: Missing solid formation enthalpy triggers `ENTHALPY PARAMETERS ARE MISSING`; supply via `PROP-DATA USRDEF`.
5. **Global single-method rigidity**: Use multiple `PROPERTIES` sections or block-level `PROPERTIES` overrides when a plant mixes high-T gas/combustion (`RGIBBS` / `PENG-ROB`) with aqueous electrolyte scrubbing (`ELECNRTL` / `ENRTL-RK`).
