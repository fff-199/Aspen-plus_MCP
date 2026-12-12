# Reactors, Kinetics, Solids, PSD & Multiphase Unit Operations Guide

> Clean-room engineering reference for Aspen Plus reactor families (`RYIELD`, `RSTOIC`, `REQUIL`, `RGIBBS`, `RCSTR`, `RPLUG`, `RBATCH`, and multiphase `RXRPLUS`), kinetic expression pitfalls, solids/PSD/nonconventional (`NC`/`NCPSD`) modeling, and solid-processing units (`CRUSHER`, `SCREEN`, `CYCLONE`, `FLUIDBED`, `CRYSTALLIZER`, `DRYER`, `CFUGE`).
>
> All correlations cited here (Ergun, Arrhenius, LHHW, Wen-Yu, Haider-Levenspiel, Broadhurst-Becker, Davidson-Harrison, Muschelknautz, Leith-Licht, Whiten PBM, Bond/Rittinger/Kick, MSMPR, Watson, Colebrook-White) are published chemical engineering literature models.

---

## 1. Reactor Family Matrix (Flow Regime x Thermodynamic/Kinetic Closure)

Aspen Plus unit reactors are organized along two orthogonal axes: **hydrodynamic mixing regime** (mixed CSTR, plug-flow PFR, transient batch, multiphase bed) and **reaction closure** (yield, stoichiometry, chemical equilibrium, Gibbs minimization, rigorous kinetics).

| Block | Closure Model | Governing Equations | Key Strengths & Traps |
|---|---|---|---|
| **`RYIELD`** | Black-box yield redistribution | Outlet mass/mole yields specified directly + isothermal/adiabatic flash | Useful for coal/biomass pyrolysis (`NC`/`NCPSD`); does **not** enforce atom balance unless externally verified; check yield sum = `1.0`. |
| **`RSTOIC`** | Specified conversion stoichiometry | $\Delta n_i = \sum_r \nu_{ir}\xi_r$ + flash | Fast mass/heat-of-reaction model. Verify element conservation manually; remember COM dual tables `COEF` (reactants) and `COEF1` (products). |
| **`REQUIL`** | Equilibrium constant algebraic root-finding | $K_{\text{eq},r}(T) = \prod_i a_i^{\nu_{ir}}$ with optional $\Delta T_{\text{app}}$ | Requires linearly independent reactions (linearly dependent sets become singular). User-entered `EQUILCON` constants may be ignored depending on equilibrium-basis configuration; verify against $\Delta G^\circ(T)$. |
| **`RGIBBS`** | Element-constrained Gibbs free-energy minimization | $\min \sum_{p,i} n_{p,i}\mu_{p,i}(T,P,\mathbf{n}_p)$ s.t. $\mathbf{A}\mathbf{n}=\mathbf{b}$ | No reaction stoichiometry required; supports restricted equilibrium ($\Delta T_{\text{app}}$) and electrolyte coupling. **Trap**: `RGIBBS` discovers *all* atom-conserving pathways within the allowed product list (e.g., unwanted methanation in hydrodealkylation). Always validate via **atom balance**, never total mole balance. |
| **`RCSTR`** | Steady-state or dynamic CSTR | $\mathbf{F}_{\text{in}} - \mathbf{F}_{\text{out}} + V_{\text{holdup}}\mathbf{r}(\mathbf{C}_{\text{out}}, T) = \mathbf{0}$ | Supports `POWERLAW`, `LHHW`, `GENERAL`, `EQUIL`, and user kinetics. **Critical trap**: liquid-phase operation must set `\Data\Blocks\<B>\Input\PHASE = 'L'` via COM; otherwise Aspen defaults to vapor phase (`'V'`). Requires explicit holdup (`VOL`, `RES-TIME`, or `CATWT`). |
| **`RPLUG`** | 1D axial ODE/DAE integration | $\frac{dF_i}{dz} = A_c r_i(T,P,\mathbf{C})$, coupled with $\frac{dT}{dz}$ and $\frac{dP}{dz}$ | Supports isothermal, adiabatic, constant-coolant, co-current, and counter-current heat transfer, plus packed-bed Ergun pressure drop. **Trap**: `COUNTER-CURRENT` cooling turns the axial IVP into a two-point boundary-value problem (BVP) requiring shooting iterations that can diverge on strongly exothermic reactions. |
| **`RBATCH`** | Transient batch / semi-batch DAE | $\frac{dn_i}{dt} = V_R r_i(t)$ with feed profiles and stop criteria | Supports charging/feeding schedules, heat transfer, and event-triggered stop criteria (`STOP CRITERIA`). |
| **`RXRPLUS`** | Equation-oriented multiphase reactor framework | Coupled hydrodynamics + kinetics for `CSTR`, `PFR`, `TBR` (trickle bed), and `BFB` (bubbling fluidized bed) | Uses open-equation solvers and external kinetic configuration; handles film mass/heat resistance, radiant transfer, and smooth power-law regularization near zero concentration. |

---

## 2. Six-Axis Reactor & Kinetics Preflight Audit (`R1`–`R6`)

Run these six checks before trusting any reactor simulation—especially when `PER_ERROR = 0`:

| Axis | Check | Failure Code / Symptom | Engineering Remedy |
|---|---|---|---|
| **`R1` Stoichiometry & Atom Balance** | Compute element residual $\sum_i \nu_{ir} \mathbf{e}_i$ for every reaction; verify `RYIELD` mass/mole yield sum equals `1.0`. | `STOIC_MASS_OR_ATOM_IMBALANCE`; `RYIELD_SUM_NOT_UNITY` | Balance every reaction stoichiometrically before `.inp` import (imbalanced `STOIC` often fails at parse time with COM `2041`). Normalize `RYIELD` fractions strictly to `1.0`. |
| **`R2` Arrhenius Units & Overflow/Underflow** | Check $k_0 > 0$, verify $E_a$ unit tags (`<kJ/mol>`, `<cal/mol>`, `<J/kmol>`), and check $E_a/(RT)$ magnitude. | `NONPOSITIVE_PRE_EXP`; `ARRHENIUS_UNDERFLOW_SILENT_ZERO` ($E_a/(RT) > 80.59$); `NEGATIVE_EA_EXTREME_OVERFLOW` | Under `IN-UNITS MET`, bare `ACT-ENERGY` defaults to `kcal/mol` (NOT `J/kmol`!). Always emit explicit `<unit>` tags (e.g., `ACT-ENERGY=50000 <kJ/mol> T-REF=353.15 <K>`). An un-tagged `J/kmol` number read as `kcal/mol` pushes $E_a/(RT) \gg 80.6$, causing $\exp(-E_a/RT) \to 0$ with **`BLKSTAT = 0` and zero conversion** (silent failure). |
| **`R3` Phase, Concentration Basis & Holdup** | Match reaction phase (`V`/`L`) with actual stream phase at reactor $(T,P)$; verify `RBASIS=CAT-WT` has nonzero catalyst mass/loading; verify `RCSTR` has `VOL` or `RES-TIME`. | `PHASE_MISMATCH_LIQUID_IN_VAPOR_ONLY`; `MISSING_CATALYST_FOR_CAT_WT_RBASIS`; `RCSTR_NO_HOLDUP_OR_RESTIME` | Liquid `RCSTR`: write `\Data\Blocks\<B>\Input\PHASE = 'L'` via COM. Catalyst-basis kinetics (`RBASIS=CAT-WT`): explicitly populate `CATWT` (or bed density + voidage); missing catalyst silently multiplies the rate by zero. Note that `VOL`, `VFR`, and `CATWT` are independent storage slots. |
| **`R4` LHHW / `GENERAL` Wiring** | Verify kinetic factor, driving-force terms, and adsorption terms align with `NTERM-ADS`; confirm activity/partial-pressure basis (`CBASIS=PARTIALPRES`, `PRES-UNIT`). | `LHHW_INCOMPLETE_RATE_TERMS`; `LHHW_ADSORP_LEN_MISMATCH`; `LHHW_INP_MISSING_ACTIVITY_WIRING` | Every `ADSORP-EXP` vector length must match `NTERM-ADS`. Avoid hand-authoring complex LHHW chemistry from scratch in `.inp` (see Section 3.1). |
| **`R5` Thermal Stability & Geometry** | Verify reactor thermal specification (`TEMP` or `DUTY`), `RPLUG` tube geometry (`LENGTH`, `DIAM`, `NTUBE`), adiabatic temperature rise, and counter-current BVP sensitivity. | `REACTOR_MISSING_TEMP_OR_DUTY`; `RPLUG_MISSING_TUBE_GEOMETRY`; `RPLUG_ADIABATIC_MODE`; `RPLUG_COUNTERCURRENT_BVP_SENSITIVITY` | Converge exothermic `RPLUG` in isothermal or co-current mode first to establish temperature bounds before enabling `COUNTER-CURRENT` cooling. |
| **`R6` Ergun Packed-Bed Pressure Drop** | Check $0 < \varepsilon < 1$ (`BED-VOIDAGE`) and confirm particle diameter (`DIA-PART`) is positive whenever Ergun pressure drop is active. | `ERGUN_INVALID_BED_VOIDAGE`; `ERGUN_MISSING_PARTICLE_DIAMETER` | The classic two-term Ergun equation uses viscous coefficient `150` and inertial coefficient `1.75`: $-\frac{dP}{dz} = \frac{150\mu(1-\varepsilon)^2}{d_p^2\varepsilon^3}u_s + \frac{1.75\rho(1-\varepsilon)}{d_p\varepsilon^3}u_s^2$. Missing `DIA-PART` or boundary voidage breaks pressure-drop integration. |

---

## 3. Five Verified `.inp` / COM Reactor Pitfalls

1. **`.inp` vs. `.bkp` Keyword Split (`COM 2041`)**:
   Several keywords that appear in `.bkp` exports or GUI property sheets are rejected with `COM 2041` when cold-imported via `InitFromFile2` from a raw `.inp` file:
   - `RPLUG`: `DP-FCOR=ERGUN`, `DIA-PART`
   - `RCSTR`: `VALID-PHASES`, `OPT-TSPEC=CONST-TEMP` combined with `REAC-TEMP`
   - `POWERLAW`: explicitly writing the default `RBASIS=REAC-VOL` (omit it to get reactor-volume basis), or non-standard rate unit tags such as `<m3/kmol-s>`
   - **LHHW (`GENERAL`)**: Cold-importing hand-edited LHHW chemical replacements from `.inp` is extremely brittle. **Standard workaround**: start from a valid `.bkp` archive that already holds the LHHW / Ergun structure, then mutate `PRE_EXP`, `ACT_ENERGY`, `CATWT`, or temperatures through the COM tree.
2. **`Export(4)` `PROP-TABLE PURE-*` Silently Blocks `Run2()`**:
   If a `.inp` generated via `Export(4)` contains `PROP-TABLE PURE-1` / `PURE-2` blocks, re-importing it with `InitFromFile2` can create malformed generic nodes that cause `Run2()` to return immediately without running the engine (`PER_ERROR` remains `None`). Strip `PROP-TABLE PURE-*` paragraphs before re-importing (`aspen-auto` does this automatically).
3. **`PER_ERROR = 1` Is Not Always a Failure**:
   Harmless input-translator `INFORMATION` messages (for example, defaulting an unspecified `T-SPEC` to inlet temperature) can set root `PER_ERROR = 1` even when the simulation completed cleanly. Always verify convergence using **`UOSSTAT2 == 8`** (run completed normally) and **`BLKSTAT == 0`** on every active block, rather than rejecting `PER_ERROR == 1` blindly.
4. **Damkohler ($Da$) Equilibrium-Clamping False Negative During Kinetic Calibration**:
   When calibrating or perturbing `PRE_EXP` on a reversible reaction (e.g., reverse water-gas shift or methanol synthesis), check whether the baseline reactor operates at high Damkohler number ($Da \gg 10$). In the equilibrium-limited regime, doubling `PRE_EXP` produces virtually zero change (or even a slight thermal shift in the opposite direction) at the outlet—making it look as if the COM parameter write failed! Lower `PRE_EXP` into the kinetically controlled regime ($Da \sim 0.1\text{–}1$) to verify parameter sensitivity cleanly.
5. **Profile Vector Node Trap (`B_PRES` Returns Count, Not Pressure)**:
   Reading `.Value` directly on an array parent such as `\Data\Blocks\R2\Output\B_PRES` returns the array dimension count (e.g., `1`), not the outlet pressure. Read the outlet stream scalar `\Data\Streams\<OUT>\Output\PRES_OUT\MIXED` (or iterate the child elements of the profile node).

### Reactor Kinetics Concentration Basis & Smooth Power-Law Notes
- When converting published kinetics between `MOLARITY` (kmol/m3), `MOLEFRAC`, `MASSFRAC`, and `PARTIALPRES`, remember that Aspen's aqueous reference molarity is pure water ($\approx 55.51\text{ kmol/m}^3$) and that switching `CBASIS` requires rescaling `PRE-EXP` consistently (e.g., multiplying by total molar density $\rho_m^{\sum \alpha_i}$ when moving from `MOLARITY` to `MOLEFRAC`).
- In `RXRPLUS` multiphase kinetics with fractional reaction orders ($p < 1$), rates are smoothly regularized below a small concentration cutoff $x_{\text{cut}}$ so derivatives remain $C^1$-continuous as $x \to 0$.
- For `RGIBBS` validation: **always verify element balances (C, H, O, N, etc.)**, never total molar flow, because non-equimolar reactions (e.g., methanation $\mathrm{C}_6\mathrm{H}_6 + 9\mathrm{H}_2 \to 6\mathrm{CH}_4$, $\Delta n = -4$) legitimately change total moles.

---

## 4. Solids, Particle Size Distribution (PSD) & Nonconventional (`NC`/`NCPSD`) Modeling

### 4.1 Substream Topology & `DEF-STREAMS`

Aspen Plus partitions chemical species across three physical stream classes:

| Substream | Physical Meaning | Required `DEF-STREAMS` | Typical Use |
|---|---|---|---|
| `MIXED` | Conventional fluid/molecular species (vapor/liquid VLE/VLLE) | `CONVEN` | Gases, liquids, dissolved electrolytes |
| `CISOLID` / `CIPSD` | Conventional inert solids with fixed formula (e.g., $\mathrm{CaCO}_3$, $\mathrm{Al(OH)}_3$, $\mathrm{SiO}_2$), without / with PSD | `MIXCI` / `MIXCIPSD` | Crushing, screening, crystallization, cyclones, fluidized beds |
| `NC` / `NCPSD` | Nonconventional heterogeneous solids (coal, biomass, ash, char, sludge) defined by attribute vectors, without / with PSD | `MCINC` / `MCINCPSD` | Combustion, gasification, pyrolysis, mineral processing |

**Critical rule**: Do **not** leave solid species inside `MIXED` when modeling solids handling or PSD units (`Crusher`, `Screen`, `Cyclone`, `Fluidbed`). Placing solids in `MIXED` silently bypasses PSD tracking and distorts phase equilibrium.

### 4.2 Nonconventional (`NC`/`NCPSD`) Attributes & Property Models
- Required component attribute vectors for coal/biomass:
  - `PROXANAL` (Proximate analysis: Moisture, Fixed Carbon, Volatile Matter, Ash; dry-basis FC+VM+Ash = `100%`)
  - `ULTANAL` (Ultimate analysis: Ash, C, H, N, Cl, S, O; dry-basis sum = `100%`)
  - `SULFANAL` (Sulfur forms: Pyritic, Sulfate, Organic; sum = total S in `ULTANAL`)
- Standard `NC-PROPS` assignments:
  - Enthalpy: `HCOALGEN` (coal/char via Boie/Dulong/Grummel-Davis heating value correlations, reference `298.15 K`) or `ENTHGEN`
  - Density: `DCOALIGT` (IGT correlation for coal/char true density) or `DNSTYGEN`

### 4.3 PSD Discretization & Moments
- Aspen Plus discretizes continuous distributions (`GGS` Gates-Gaudin-Schuhmann, `RRSB` Rosin-Rammler-Sperling-Bennet, `LOG-NORMAL`, `NORMAL`) onto a user particle-size mesh via cumulative undersize differences:
  $$\Delta Q_3(d_i) = Q_3(d_{i+1}) - Q_3(d_i), \qquad \sum_i \Delta Q_3(d_i) = 1.0$$
- Standard PSD moments (`0`th through `3`rd) yield characteristic diameters: number-mean ($D_{10}$), Sauter mean ($D_{32}$), median ($D_{50}$), $D_{80}$, and $D_{63.2}$ (RRSB characteristic size at $1 - e^{-1}$).

---

## 5. Six-Axis Solids & PSD Preflight Audit (`S1`–`S6`)

| Axis | Rule | Intercept Code | Engineering Fix |
|---|---|---|---|
| **`S1` Stream Class** | Any flowsheet containing PSD/solids blocks (`CRUSHER`, `SCREEN`, `CYCLONE`, `FLUIDBED`, etc.) must activate `CIPSD`/`NCPSD`/`CISOLID`/`NC` in `DEF-STREAMS`. | `SOLIDS_BLOCK_WITHOUT_PSD_STREAM_CLASS` / `SOLID_SPECIES_IN_MIXED_SUBSTREAM_NOTE` | Set `DEF-STREAMS MIXCIPSD ALL` or `MCINCPSD ALL` and move solid feeds into the proper substream. |
| **`S2` PSD Normalization** | Discrete mass fractions across all PSD size intervals must sum to `1.0` (within tolerance). | `PSD_DISCRETE_FRAC_SUM_INVALID` | Renormalize interval fractions so $\sum \Delta Q_3 = 1.0$ and verify mesh endpoints are strictly monotonic. |
| **`S3` NC Element Conservation** | `ULTANAL` and `PROXANAL` dry-basis sums must equal `100%`, and `HCOALGEN`/`DCOALIGT` (or general models) must be mounted. | `NC_ULTANAL_SUM_IMBALANCE` (critical) / `NC_ULTANAL_MINOR_IMBALANCE` (warn) | Close `ULTANAL` and `PROXANAL` to exactly `100.0%` (even minor `101.3%` imbalances skew heating value and atom closures). |
| **`S4` Crusher / Screen Geometry** | Crusher Closed-Side Setting must be strictly smaller than Open-Side Setting (`CSS < OSS`); screen aperture and efficiencies must be in physical bounds. | `CRUSHER_CSS_GREATER_THAN_OSS` | Ensure `0 < CSS < OSS` and match crusher type to its valid selection/breakage model pair (Section 6.1). |
| **`S5` Fluidbed / Cyclone / Dryer Bounds** | Fluidized-bed distributor orifice count/diameter, vessel height/diameter must be positive; dryer must satisfy `CRIT-MOIST > EQ-MOIST`. | `FLUIDBED_INVALID_ORIFICE_OR_GEOMETRY`; `DRYER_EQUIL_EXCEEDS_CRIT_MOISTURE` | Enforce `EQ-MOIST < CRIT-MOIST`; verify cyclone inlet gas velocity stays within design envelope after any upstream temperature change. |
| **`S6` Crystallizer Closure** | Crystallizer requires valid crystal stoichiometry or solubility curve definition. | `CRYSTALLIZER_MISSING_STOIC_OR_SOLUBILITY` | Supply solubility vs. temperature table or reaction stoichiometry plus operating temperature/cooling duty. |

---

## 6. Solid-Processing Unit Operations & Verified Engineering Pitfalls

### 6.1 `CRUSHER` & `SCREEN` (Comminution & Classification)
- **Population Balance Matrix (Whiten PBM)**: Crusher outlet PSD follows the closed-form comminution transfer matrix:
  $$\mathbf{M} = (\mathbf{I} - \mathbf{C})(\mathbf{I} - \mathbf{B}\mathbf{C})^{-1}$$
  where $\mathbf{C}$ is the diagonal classification/selection matrix and $\mathbf{B}$ is the lower-triangular column-normalized breakage matrix. Power laws follow Bond's, Rittinger's, or Kick's law.
- **Legal Selection / Breakage Model Pairings**:
  - **Jaw (`JAW`)**: Selection `WHITEN`; Breakage `VOGEL` or `AUSTIN`
  - **Cone (`CONE`)**: Selection `KING`; Breakage `VOGEL` or `AUSTIN`
  - **Impact / Hammer (`IMPACT-MILL`, `HAMMER-MILL`)**: Selection `VOGEL` or `AUSTIN`; Breakage `VOGEL`, `AUSTIN`, or `KERLIN`
  - **Gyratory / Roll / Cage (`GYRATORY`, `SINGLE-ROLL`, `MULTIPLE-ROL`, `CAGE-MILL`)**: `BOM` or `USER-SPEC`
- **Key COM Outputs**:
  - `CRUSHER`: `POWER`, `INLET_D80`, `OUTLET_D80`, `INLET_D50`, `OUTLET_D50`, `SAUTER_IN`, `SAUTER_OUT` (tightening `CSS` reduces `OUTLET_D80` and increases `POWER`).
  - `SCREEN`: `EFF`, `TAGGART_EFF`, `OVERSZ_EFF`, `UNDERSZ_EFF`, `FINES_D50` (partition curves follow Whiten / Plitt forms).

### 6.2 `FLUIDBED` & `CYCLONE` (Fluidization & Gas-Solid Separation)
- **Fluidized Bed Hydrodynamics**:
  - Minimum fluidization velocity $u_{mf}$ via **Wen-Yu** or **Ergun** quadratic root on the Archimedes number $Ar = \frac{d_p^3 \rho_g (\rho_s - \rho_g) g}{\mu_g^2}$, with minimum fluidization voidage $\varepsilon_{mf}$ (e.g., Broadhurst-Becker: $\varepsilon_{mf} = 0.586\,\phi_s^{-0.72}\,Ar^{-0.029}\,(\rho_g/\rho_s)^{0.021}$).
  - Terminal settling velocity $u_t$ via **Haider-Levenspiel**; bubble rise velocity via **Davidson-Harrison** ($u_b = u_0 - u_{mf} + 0.71\sqrt{g d_b}$), bubble fraction $\delta_b = (u_0 - u_{mf})/u_b$.
  - Total pressure drop decomposes into distributor drop (`DISTR_DPCALC`) + dense bed static drop (`BED_DPCALC`) + freeboard (`FREE_DPCALC`) = `TOT_DPCALC`. Dense-bed + freeboard heights sum strictly to vessel `HEIGHT`.
- **Critical `FLUIDBED` Pitfalls (Verified)**:
  1. **Silent Unattached Reaction Trap**: Defining a flowsheet `REACTIONS` set without attaching `REACTIONS RXN-ID` inside `BLOCK <FB>` produces `BLKSTAT = 0` with **zero chemical conversion**! Always confirm reaction attachment AND check nonzero outlet conversion (note `\Output\MOLE_GEN` returns `None` if no reaction is attached).
  2. **COM Output Node Name**: Minimum fluidization velocity $u_{mf}$ lives at **`\Output\VELOCITY`** (not `UMF`).
- **Cyclone (`CYCLONE`) Velocity Envelope Pitfall**:
  - Uses **Muschelknautz** / **Leith-Licht** efficiency and vortex pressure-drop correlations.
  - **Thermal-expansion velocity alarm**: For a fixed cyclone diameter, raising upstream reactor/fluidbed temperature reduces gas density and increases volumetric flow rate, which can push cyclone inlet velocity above its design ceiling (`CYC_BLKSTAT = 2`). Always re-check cyclone `EFF_OUT`, `PDROP`, `SOLD_RECOV`, and `BLKSTAT` after changing upstream temperatures. Note that `D50` and `BU_RATIO` may return `None` in certain simplified modes; guard against `None` in automation scripts.

### 6.3 `CRYSTALLIZER` (MSMPR Moment Balance)
- Steady-state Mixed-Suspension Mixed-Product-Removal (MSMPR) crystallization obeys exponential population density $n(L) = n^0 \exp(-L / (G\tau))$, whose $j$-th analytical moments are:
  $$m_j = j!\, n^0 (G\tau)^{j+1}, \qquad \frac{L_{50}}{G\tau} \approx 3.6721$$
- Supports `GGS`, `RRSB`, `LOG-NORMAL`, and `NORMAL` PSD output modes (`D50`, `D63`), plus batch crystallization stop criteria.

### 6.4 `DRYER` (Convective, Contact, Spray)
- **Three Configurations**:
  1. **`CONVECTIVE`**: Direct gas-solid heat/mass transfer governed by Lewis and Sherwood analogies (`INSOL`/`INGAS`/`OUTSOL`/`OUTGAS` ports required; adaptive internal time-step contraction occurs when moisture gradients are steep).
  2. **`CONTACT`**: Indirect heated wall drying (`INDHEATTEMP`); raising jacket temperature drives outlet solid moisture down (`OUSOL_MO_CON -> 0`) while raising computed duty (`ADQ`).
  3. **`SPRAY`**: Supports Hollow Cone, Two-Fluid, and Rotary Atomizer nozzles with Rosin-Rammler or Log-Normal droplet distributions. Latent heat follows the **Watson correlation**:
     $$\Delta H_v(T) = \Delta H_{v,b}\left(\frac{1 - T/T_c}{1 - T_b/T_c}\right)^{0.38}$$
     Rotary atomizers check tip speed $u_{\text{tip}} = \pi D n$ (typical envelope `85–300 m/s` depending on wheel type) and vane liquid loading (`3,000–60,000 kg/(hr·m)`).
- **Mandatory Constraint**: `CRIT-MOIST > EQ-MOIST` (inverted moisture limits fail preflight and distort falling-rate drying).
- **Key COM Outputs**: Read `DRYER\Output\ADQ` (computed heat duty), `DRYER\Output\OUSOL_MO_CON` (outlet solid moisture content), and outlet stream component flows/temperatures (avoid assuming every optional branch node is non-`None`).

### 6.5 `CFUGE` (Centrifugal Dewatering)
- **Supported Types**: `PERFORATED BOWL` (filtering basket), `DECANTER`, `DISC`, `PUSHER` (single/multi-stage with wash), and `SOLIDS SEPARATOR`; classification methods include `IDEAL SEPARATION`, `STOKES`, `SIMPLIFIED STOKES`, `SCHUBERT`, `LANGELOH`, `BRAUER`.
- **Cake Dewatering Physics**: Residual saturation $S_\infty$ is governed by the centrifugal **Bond number** $Bo = \frac{\rho_L a_c d_p^2}{\sigma}$ combined with capillary rise height $h_c$ inside cake thickness $H$:
  $$S = S_\infty \frac{H - h_c}{H} + \frac{h_c}{H}$$
  (capped by inlet moisture).
- **Hard Cake Porosity Bounds**: Bulk cake porosity $\varepsilon$ is strictly constrained to **`[0.24, 0.95]`** (values below `0.24` violate densest sphere packing; values above `0.95` fail validation).

### 6.6 COM Staging Hygiene for Multi-Run Solids/Archive Workflows
- When running back-to-back `.bkp` simulations in pure-ASCII staging directories, isolate each case into its own clean subdirectory (`stage/case1`, `stage/case2`) and remove leftover `$...$backup.bk$` / temporary lock files between runs so the COM host never stalls on stale archive recovery locks.
