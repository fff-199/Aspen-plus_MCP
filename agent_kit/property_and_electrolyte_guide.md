# Thermodynamic Property Method & Electrolyte Engineering Guide

> First-principles property method selection, binary interaction parameter (BIP) discipline,
> and electrolyte / Pitzer modeling safeguards.

## 1. First-Principles Route Selection (`gamma-phi` vs. `phi-phi`)

Vapor-liquid equilibrium equates vapor and liquid fugacities for every component. Two primary families govern Aspen Plus property methods:

| Route | Vapor Model | Liquid Model | Primary Domain | Typical OptionSets |
|---|---|---|---|---|
| **Activity Coefficient (`gamma-phi`)** | Ideal gas / RK / HOC virial | Activity coefficient `gamma_i` | Low-to-moderate pressure (< 10–15 bar), polar, hydrogen-bonding, azeotropes, LLE/VLLE, electrolytes | `NRTL`, `NRTL-RK`, `NRTL-HOC`, `UNIQUAC`, `WILSON`, `ELECNRTL`, `PITZER` |
| **Equation of State (`phi-phi`)** | Cubic / SAFT / Multi-param EOS | Same EOS | High pressure, supercritical gases, hydrocarbons, syngas, LNG/cryogenics, refinery | `PENG-ROB`, `PR-BM`, `RK-SOAVE`, `RKS-BM`, `LK-PLOCK`, `BWRS`, `PC-SAFT`, `CPA` |
| **EOS + `gE` Mixing Rules** | Cubic EOS | EOS with `gE` mixing rule | High-pressure polar + supercritical gas mixtures | `PSRK`, `PRMHV2`, `PRWS`, `RKSWS` |
| **Special-Purpose** | Dedicated | Dedicated | Pure water/steam, solids processing, polymers | `STEAMNBS`, `IAPWS-95`, `SOLIDS`, `POLYNRTL`, `POLYSAFT` |

## 2. High-Frequency Decision Rules & Traps

1. **Polar non-ideal mixtures & azeotropes (default)**: Start with `NRTL` (< 5 bar) or `NRTL-RK` (5–15 bar), or `UNIQUAC` / `UNIQ-RK` for molecules with large size asymmetry.
2. **Carboxylic acids (acetic, formic, propionic acid)**: **Always** use Hayden-O'Connell vapor association (`NRTL-HOC` or `UNIQ-HOC`). Ideal-gas vapor models mispredict vapor composition by > 10% due to strong vapor-phase dimerization.
3. **LLE / VLLE / Decanters / Extraction**: Use `NRTL` or `UNIQUAC` with LLE-fitted parameters. **Never use `WILSON`** (Dead-End #10: mathematically incapable of predicting liquid-liquid phase splitting).
4. **Supercritical light gases in polar liquids (`H2`, `N2`, `O2`, `CO`, `CH4`, `CO2`)**: Under activity-coefficient models, declare supercritical solutes in `HENRY-COMPS`, or switch to `PSRK` / `PRMHV2` / `CPA` at elevated pressures.
5. **Missing BIPs (`NOASPENPCD` silent-ideal failure)**: Cold-loading an `.inp` containing `/ NOASPENPCD` without explicit `BPVAL` rows zeroes missing binary parameters (`gamma = 1`), silently destroying azeotropes and phase splits while reporting `PER_ERROR = 0`. Omit `/ NOASPENPCD` so Aspen loads its licensed databanks, or explicitly supply verified BIPs / `UNIF-DMD` screening.
6. **Pure water / steam utility cycles**: Use `STEAMNBS` or `IAPWS-95` (or attach `FREE-WATER=STEAMNBS` on hydrocarbon blocks with a free water phase).

## 3. Electrolyte Thermodynamics (`ELECNRTL`, `ENRTL-RK`, `PITZER`)

### Choosing Between `ELECNRTL`, `ENRTL-RK`, and `PITZER`
- **`ELECNRTL`** (default for general aqueous electrolytes): Preferred for general aqueous salts, acids/bases, neutralization, salting-out, and precipitation up to moderate-high ionic strength. Good default databank coverage for `GMELCC` pair parameters.
- **`ENRTL-RK`**: Specialized for amine/acid-gas capture (`MEA`/`MDEA`/`PZ`/`NH3` + `CO2`/`H2S`) when backed by the acid-gas databank (`APESV140 ACIDGAS`) or explicit `GMENCC` pair parameters.
  - **Critical Silent Trap**: Using `ENRTL-RK` on general aqueous salts **without** `ACIDGAS` or explicit `GMENCC` parameters silently collapses to long-range PDH-only behavior (salting-out and salt precipitation vanish with `PER_ERROR = 0`).
- **`PITZER` / `B-PITZER`**: Preferred for concentrated multi-salt brines (> 6 molal) and evaporite co-precipitation.
  - **Dead-End #12**: Ternary Pitzer parameters (`GMPTPS`) cannot be safely injected via `.inp` `BPVAL`/`PPVAL` (parser rejection or silent drop of 3rd ion `CID2B`). Always insert via COM `Elements.InsertRow(0, 0)` on `\Data\Properties\Parameters\Electrolyte Pair\GMPTPS-1\Input\...\GMPTPS`.

### Mandatory Electrolyte Checklist
1. Declare ionic species explicitly (e.g., `NA+`, `CL-`, `H3O+`, `OH-`, `HCO3-`, `CO3--`) and verify standard enthalpy/Gibbs formation parameters (`DHFORM`/`DGAQFM`).
2. Add a `CHEMISTRY` block for weak electrolytes, acid-base dissociation, hydrolysis, and salt precipitation equilibria.
3. Set `TRUE-COMPS=YES` in `PROPERTIES` so true ionic speciation and pH are reported explicitly rather than masked in apparent components.
4. **Check `K-STOIC` concentration basis**: Confusing molality vs. mole-fraction basis in `K-STOIC` equilibrium constants shifts `pK` by `ln(55.51) ≈ 4.02` (~1.75 pH units error!). Always verify the active `BASIS` (`MOLALITY` vs. `MOLE-FRAC`).
5. **Acid gases (`CO2`, `H2S`, `SO2`)**: Declare as `HENRY-COMPS` paired with `CHEMISTRY` dissociation reactions rather than relying on plain vapor-pressure VLE.

## 4. `KOP` Option Codes

Property model option codes (`KOP(1)`, `KOP(2)`, ...) control sub-model variants (e.g., `PITZER` `KOP(1)` unsymmetrical electrostatic mixing, `BK10` `KOP(1)` paraffin vs. aromatic pseudocomponents, `ESPR` `KOP(1)` Soave vs. Boston-Mathias alpha, `GMRENON` `KOP(2)` Dataset 1 vs. Dataset 2). Query `aspen_kop_lookup` and apply overrides via COM `\Data\Properties\Property Methods\<OPSET>\Input\OPCODE\#<slot>`.
