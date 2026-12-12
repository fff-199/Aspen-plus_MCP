# Distillation Engineering Guide (`RadFrac`, Complex Columns & Convergence)

> Clean-room engineering reference for Aspen Plus equilibrium distillation: block family selection,
> MESH solver behavior, degrees of freedom, complex pressure-swing & double-effect columns,
> COM/.rep semantics, and verified troubleshooting prescriptions.
>
> For 3-phase VLLE/decanters, tray hydraulics (Bennett-83/Fair-61), and rate-based (`RateSep`)
> columns, see `aspen://knowledge/distillation-vlle-hydraulics-ratesep`.

---

## 1. Distillation Block Family Selection

| Tier | Block | Physical Model & Best Engineering Use |
|---|---|---|
| **Shortcut Design** | `DSTWU` | Winn–Underwood–Gilliland shortcut: estimates $R_{\min}$, $N_{\min}$, actual stages, and feed stage from key-component recoveries for initializing `RADFRAC`. |
| **Shortcut Rating** | `DISTL` | Edmister shortcut: given stages, reflux ratio, and `D:F`, estimates top/bottom split and duties. |
| **Petroleum Shortcut** | `SCFRAC` | Multi-sidedraw shortcut crude fractionator. |
| **Rigorous Workhorse** | **`RADFRAC`** | Primary workhorse for >95% of industrial columns: 2-phase VLE, 3-phase VLLE + internal `DECANTERS`, reactive distillation, extractive/PSD/double-effect columns, tray/packing hydraulics, and integrated **RateSep** rate-based mode. |
| **Coupled Multi-Column** | `MULTIFRAC` | Simultaneous solution of tightly thermally coupled multi-column complexes (e.g., Petlyuk / dividing-wall / complex side-strippers). |
| **Refinery Fractionator** | `PETROFRAC` | Crude atmospheric/vacuum towers and FCC main fractionators with multiple pumparounds and stripping steam. (`REBOILER=KETTLE` is valid here, NOT in `RADFRAC`.) |
| **Batch Distillation** | `BATCHFRAC` | Dynamic ODE integration of column holdup, time-varying reflux policies, and multi-cut batch distillation. |
| **Companion Units** | `EXTRACT` / `DECANTER` | Liquid-liquid extraction columns and external liquid-liquid phase separators. |

---

## 2. Equilibrium `MESH` Physics & Four-Layer Solver Behavior

### 2.1 Equilibrium Stage `MESH` System
For $N$ stages and $C$ components, each equilibrium stage solves $2C+3$ coupled nonlinear equations:
- **M** (Component Material Balances) + optional liquid-holdup reaction source $R_{i,j} = V_{\text{liq},j}\sum_k \nu_{i,k} r_k$;
- **E** (Vapor-Liquid Equilibrium): $y_{i,j} = K_{i,j}(T_j, P_j, \mathbf{x}_j, \mathbf{y}_j) x_{i,j}$ (optionally damped by Murphree efficiency $E_{mv}$);
- **S** (Summation): $\sum x_{i,j} = 1$, $\sum y_{i,j} = 1$;
- **H** (Stage Enthalpy Balance): dominated by latent heat ($\Delta H_{\text{vap}}$), requiring latent-heat normalization so energy residuals stay $O(1)$ alongside molar residuals.
- **Total Condenser (`CONDENSER=TOTAL`)**: Stage 1 has $V_1 = 0$ and is **not** a VLE flash stage; composition satisfies $x_{i,1} = y_{i,2}$, while bubble-point summation $\sum K_{i,1}(T_1) x_{i,1} - 1 = 0$ determines $T_1$.
- **Block-Tridiagonal Sparsity**: Stage $j$ couples directly only to $(j-1, j, j+1)$, yielding a highly sparse block-tridiagonal Jacobian (>90% zeros) solved via sparse LU factorization with step damping ($\Delta T_{\max}$ clipping and composition bounds).

### 2.2 Four-Layer Nested Iteration Architecture
```text
OL (Outer Loop, MAXOL=25, TOLOL=1e-4)   <- Rigorous thermo updates, K-model refits, optional hydraulic P-UPDATE
 └─ DS (Nested Column Design Specs)     <- Adjusts MOLE-RR / MOLE-D / MASS-D / FEED-FLOW to hit purity/T specs
     └─ IL (Inner Loop, Broyden)        <- Solves simplified MESH residuals with quasi-Newton rank-1 updates
         └─ FL (Stage Flash Loop)       <- Rachford-Rice phase equilibrium per stage
```

### 2.3 Algorithm Selection Rules

| System Character | Recommended `ALGORITHM` | Engineering Rationale |
|---|---|---|
| Wide-boiling hydrocarbons, refinery & near-ideal blends | `BOSTON-SULLIVAN` (Inside-Out) | Decouples expensive thermo calls from inner loop; very fast and tolerant of rough initial guesses. |
| Strongly non-ideal polar, azeotropic, reactive, narrow-boiling | `NEWTON` or `STANDARD` | Full Jacobian derivatives capture steep activity-coefficient and kinetic gradients without outer-loop oscillation. |
| **Three-phase VLLE (`NPHASE=3`)** | **`NEWTON` (mandatory)** | **Never use `BOSTON-SULLIVAN`** on 3-phase columns: simplified inner K-models deadlock across liquid-liquid phase boundaries. |
| Severe cold-start divergence / dry-stage collapse | `DAMPING=FIXED` / `T-EST` | Provide smooth top-to-bottom `T-EST` estimates and damping (`DAMP-FAC=0.4–0.6`) before switching back. |

---

## 3. Core `RadFrac` Control Parameters

| Parameter | COM Path (`\Data\Blocks\<B>\Input\...`) | `.inp` Syntax | Typical Range / Guidance |
|---|---|---|---|
| `ALGORITHM` | `...\ALGORITHM` | `PARAM ALGORITHM=NEWTON` | `STANDARD` / `NEWTON` / `BOSTON-SULLIVAN` / `SUM-RATES` |
| `NSTAGE` | `...\NSTAGE` | `PARAM NSTAGE=20` | Total stages including condenser (1) and reboiler ($N$) |
| `CONDENSER` | `...\CONDENSER` | `COL-CONFIG CONDENSER=TOTAL` | `TOTAL`, `PARTIAL-V`, `PARTIAL-V-L`, `NONE` |
| `REBOILER` | `...\REBOILER` | `COL-CONFIG REBOILER=NONE` | Omit for default kettle; `NONE` or `THERMOSYPHON` (never `KETTLE`!) |
| `D:F` | `...\D:F` | `COL-SPECS D:F=0.48` | **Preferred in recycle loops** (prevents cold-start $D \ge F$ load inversion) |
| `MOLE-D` / `MASS-D` | `...\BASIS_D` | `COL-SPECS MOLE-D=48.0` | Strictly $< F_{\text{feed}}$ |
| `MOLE-RR` | `...\BASIS_RR` | `COL-SPECS MOLE-RR=2.5` | Typically $1.1\text{–}5.0$ for conventional columns |
| `MAXOL` | `...\MAXOL` | `PARAM MAXOL=80` | Bump from 25 to 60–100 for azeotropic/coupled towers |
| `TOLOL` | `...\TOLOL` | `PARAM TOLOL=1E-4` | Default `1e-4`; tighten to `1e-5` for VLLE/reactive columns |
| `T-EST` | `...\T_EST\<stage>` | `T-EST 1 80.0 / 20 110.0` | Essential for azeotropic, reactive, and 3-phase convergence |
| `DAMPING` | `...\DAMPING` | `PARAM DAMPING=FIXED` | Tames residual oscillation with `DAMP-FAC=0.4–0.6` |

---

## 4. Degrees of Freedom & Verified Complex Column Templates

### Golden DOF Rule (`COL-CONFIG` vs `COL-SPECS`)
- **Standard column (condenser + reboiler)**: **2** specs in `COL-SPECS` (e.g., `D:F` + `MOLE-RR`).
- **Rectifier (`REBOILER=NONE`) or Stripper (`CONDENSER=NONE`)**: **1** spec in `COL-SPECS` (removing an exchanger removes 1 DOF; giving 2 specs triggers COM 2041 rejection).
- **Dead-End #11**: Never write `REBOILER=KETTLE` on `RADFRAC`. Omit `REBOILER` for the default kettle reboiler.

### Template A — Conventional & Recycle-Safe Column
```aspen
BLOCK C1 RADFRAC
    PARAM NSTAGE=12 ALGORITHM=NEWTON MAXOL=50
    COL-CONFIG CONDENSER=TOTAL
    FEEDS FEED 6 ON-STAGE
    PRODUCTS TOP 1 L / BOT 12 L
    P-SPEC 1 1.01325
    COL-SPECS D:F=0.48 MOLE-RR=2.0
```
*Note*: If cold-loading `CONDENSER=PARTIAL-V-L` from `.inp` triggers an engine load error on a workstation, load with `CONDENSER=TOTAL`, update `\Input\CONDENSER = 'PARTIAL-V-L'` via COM, `SaveAs .bkp`, and reopen.

### Template B — Pressure-Swing Distillation (PSD) & Extractive Distillation
- **Pressure-swing distillation (e.g., THF–water)**: Operate LP tower (~1.013 bar) and HP tower (~8 bar) on opposite sides of the pressure-sensitive azeotrope; pump LP distillate to HP tower and recycle HP distillate back to LP tower.
  - **Critical trap**: Ensure real `NRTL`/`NRTL-RK` binary parameters are loaded (never leave `/ NOASPENPCD` without explicit `BPVAL` rows—otherwise `gamma = 1`, the azeotrope vanishes completely, and `PER_ERROR = 0`!).
  - Initialize the recycle tear stream composition/flow to accelerate convergence.
- **Extractive distillation**: Feed high-boiling entrainer several stages above the main feed (`FEEDS SOLVENT 6 / FEED 15`) and pair with a solvent-recovery column + make-up stream.

### Template C — Thermally Coupled Double-Effect Distillation
```aspen
BLOCK C1 RADFRAC
    PARAM NSTAGE=9 MAXOL=100
    COL-CONFIG CONDENSER=TOTAL REBOILER=NONE   ; DOF = 1
    FEEDS FEED 5 ABOVE-STAGE / S2 9 ON-STAGE
    PRODUCTS DIST1 1 L / S1 9 L
    P-SPEC 1 101.325
    COL-SPECS MOLE-D=1.172

BLOCK C2 RADFRAC
    PARAM NSTAGE=11 MAXOL=100
    COL-CONFIG CONDENSER=NONE                  ; Omit REBOILER for kettle; DOF = 1
    FEEDS S3 1 ON-STAGE / FEED2 7 ABOVE-STAGE
    PRODUCTS V-TOP 1 V / BOT2 11 L
    P-SPEC 1 320.0
    COL-SPECS MASS-B=37.0

BLOCK HX HEATX
    PARAM VFRAC-HOT=0.0 CALC-TYPE=DESIGN CALC-METHOD=SHORTCUT
    FEEDS HOT=V-TOP COLD=S4
    OUTLETS-HOT S7 / OUTLETS-COLD S2

CONVERGENCE CV-1 WEGSTEIN
    TEAR S4 / V-TOP
    PARAM MAXIT=100                            ; Cold-start dual tears often need 35-60 iterations (> default 30)
```
For uncoupled duty matching before closing the heat-integration loop, use inline `SPEC` arithmetic in `DESIGN-SPEC` (avoiding `F` lines before `SPEC`):
```aspen
DESIGN-SPEC DS-1
    DEFINE QR1 BLOCK-VAR BLOCK=T1 VARIABLE=REB-DUTY SENTENCE=RESULTS UOM="kW"
    DEFINE QC2 BLOCK-VAR BLOCK=T2 VARIABLE=COND-DUTY SENTENCE=RESULTS UOM="kW"
    SPEC "QR1+QC2" TO "0"
    TOL-SPEC "0.01"
    VARY BLOCK-VAR BLOCK=T1 VARIABLE=MOLE-RR SENTENCE=COL-SPECS
    LIMITS "0.1" "5.0"
```

---

## 5. COM Paths & `.rep` Stage-1 Flow Accounting Nuance

- **COM outputs (`\Data\Blocks\<B>\Output\...`)**: `BLKSTAT`, `TOP_TEMP`, `REB_TOUT`, `COND_DUTY` (negative for cooling), `REB_DUTY` (positive for heating), `MOLE_RR`, **`MOLE_BR`** (not `BR`!), `MOLE_D`, `MOLE_B`, `B_TEMP\<stage>`, `B_PRES\<stage>`, `MOLE_L\<stage>`, `MOLE_V\<stage>`, `X\<stage>\<comp>`, `Y\<stage>\<comp>`, `K_VAL\<stage>\<comp>`.
- **Subtle `.rep` Stage-1 flow definition**:
  - In `SUMMARY OF KEY RESULTS`, `TOP STAGE LIQUID FLOW` reports **net internal reflux** returning to Stage 2: $L_{\text{reflux}} = RR \cdot D$.
  - In `*** PROFILES ***`, Stage 1 `LIQUID FLOW` reports **total liquid leaving Stage 1 including distillate draw**: $(RR + 1) \cdot D$.
  - Always account for this distinction when auditing mass balances from `.rep` tables.

---

## 6. Verified Distillation Troubleshooting Matrix

| Symptom / Error | Root Cause | Fix |
|---|---|---|
| `COM Error 2038` on load | Non-ASCII, space, or `+` in path | Stage in pure-ASCII directory (`ASPEN_STAGE_ROOT`), copy back after export |
| `COM Error 2041` on `REBOILER=KETTLE` | Invalid `RADFRAC` enum | Delete `REBOILER=KETTLE` (omit for default kettle) |
| `COM Error 2041` on `REBOILER=NONE` / `CONDENSER=NONE` | Over-specified DOF (2 specs when DOF=1) | Keep only 1 specification in `COL-SPECS` |
| `COM Error 2041` in `DESIGN-SPEC` | `F` Fortran line placed before `SPEC` | Inline arithmetic (`SPEC "QR1+QC2" TO "0"`) or place `F` after `LIMITS` |
| `PER_ERROR=0` yet azeotrope vanished | `/ NOASPENPCD` without `BPVAL` => $\gamma = 1$ | Omit `/ NOASPENPCD` or inject verified BIPs; run `aspen_preflight_audit` |
| Acetic/formic acid vapor off by >10% | Vapor-phase carboxylic acid dimerization ignored | Switch to `NRTL-HOC` or `UNIQ-HOC` |
| `INPUT ERROR - INCONSISTENT SPECIFICATIONS` | Cold-start load inversion ($D \ge F$) in recycle loop | Switch to `D:F` spec, or initialize tear flow + sequence |
| `NUMERICALLY SINGULAR JACOBIAN` | Dry stage (zero liquid / total vaporization) or huge $\Delta T$ step | Supply `T-EST` top/bottom estimates; enable `DAMPING=FIXED`, `DAMP-FAC=0.4` |
| `STRUCTURALLY SINGULAR JACOBIAN` | Decoupled specs (e.g., both `COND-DUTY` and `MOLE-RR` fixed) | Pair 1 top-end spec with 1 bottom-end spec |
| `ITERATION LIMIT REACHED` | Oscillation near tight `TOL` or infeasible purity | Relax `TOLOL=1e-4`, set `MAXOL=80`, enable fixed damping, check pinch |
| Dual-tear loop fails at iter 30 (`PER_ERROR=1`) | Cold start needs >30 Wegstein steps to fill recycle holdup | Add `CONVERGENCE CV-1 WEGSTEIN / TEAR ... / PARAM MAXIT=100` |
| Temperature inversion ($T_{\text{top}} > T_{\text{bot}}$) | Wrong `P-SPEC` pressure gradient or wrong property method | Audit stage pressures (`P_1 <= P_N`) and verify `PROPERTIES` |
| Condenser duty positive ($Q_C > 0$) or reboiler negative ($Q_R < 0$) | Supercooled feed / infeasible specification | Audit feed thermal state (`VFRAC`/`TEMP`) and `COL-SPECS` |
| Reactive distillation zero conversion (`BLKSTAT=0`) | Bare `ACT-ENERGY` in `MET` treated as `kcal/mol` (or `cal/mol`), causing `Ea/RT` underflow | Add explicit `<J/kmol>` or `<kJ/mol>` unit tag; check `R_D_CBASIS` |
| `Export(4)` truncated `.inp` | Async flush cut short by `Quit()` | Poll file size until stable across consecutive checks before closing |
