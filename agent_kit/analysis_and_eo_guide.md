# Analysis Tools, Convergence Control & Equation-Oriented (EO) Guide

> Clean-room engineering guide to Aspen Plus `SENSITIVITY`, `OPTIMIZATION`, `DESIGN-SPEC`, `CALCULATOR`, `CONVERGENCE`, `PROP-TABLE`, `DISABLE`, and Sequential Modular (`SM`) vs. Equation-Oriented (`EO`) simulation.

---

## 1. Choosing the Right Tool: Native Aspen vs. External Python Automation

| Engineering Task | Recommended Approach | Why |
|---|---|---|
| 1D / 2D regular parameter sweep inside one `.inp` | Native **`SENSITIVITY`** (single or stacked multi-`VARY`) | Runs all cases inside a single `Run2()` (often 5–10x faster than cold-restarting); results extracted via `SENSVAR` / `aspen_results_sensitivity`. |
| Single-variable feedback specification (e.g., $x_D = 0.97$ or $Q_R + Q_C = 0$) | Block-internal `SPEC`/`VARY` (for `RADFRAC`) or flowsheet **`DESIGN-SPEC`** | Fast internal secant / Broyden root finding without leaving the solver. |
| Smooth local continuous optimization | Native **`OPTIMIZATION`** (`SQP` / `COMPLEX`) | Direct gradient-based optimization across multiple `VARY` + `LIMITS`. |
| Non-smooth, multi-objective, checkpointed, or failure-tolerant global optimization | **Warm-session Python SDK** (`sweep_parameters` / `optimize_de`) | JSONL resume checkpoints, AST-safe custom objectives, automatic recovery from non-converged points. |
| Multi-case table (`CASE-STUDY`) | **Never use `CASE-STUDY` (Dead-End)** | Parsed with `PER_ERROR = 0`, yet V14 never executes the cases (tree stays at baseline, `.his` shows 1 pass, `.rep` has no case tables). Use stacked `VARY` in `SENSITIVITY` instead. |

---

## 2. Shared `DEFINE` Syntax (Used by `SENSITIVITY`, `OPTIMIZATION`, `DESIGN-SPEC`, `CALCULATOR`)

Every analysis and calculator block shares the exact same `DEFINE` grammar:

| Reference Kind | Verified `.inp` Syntax | Common Trap |
|---|---|---|
| **Component flow / fraction** | `DEFINE XB MOLE-FRAC STREAM=TOP SUBSTREAM=MIXED COMPONENT=BENZENE` (also `MASS-FRAC`, `MOLE-FLOW`, `MASS-FLOW`) | **`COMPONENT=` is mandatory**; writing `MOLE-FLOW STREAM=TOP` without `COMPONENT=` fails with COM `2041`. |
| **Total stream scalar** | `DEFINE F_IN STREAM-VAR STREAM=FEED SUBSTREAM=MIXED VARIABLE=MOLE-FLOW` (also `MASS-FLOW`, `TEMP`, `PRES`, `MASS-DENSITY`) | Use `STREAM-VAR` (never `STREAM-PROP`) for total stream flow or state variables. |
| **Block variable** | `DEFINE R1VOL BLOCK-VAR BLOCK=R1 SENTENCE=PARAM VARIABLE=VOL` (optional `ID1=<key>`) | For `HEATER`/`FLASH2` duty or temperature, `SENTENCE=PARAM VARIABLE=TEMP\|DUTY` (or `QCALC` in `RESULTS`). Always verify exact `SENTENCE` via `Export(4)` if unsure. |

---

## 3. Native `SENSITIVITY` (Single & Multi-Variable Grids)

### 3.1 Complete Working Pattern
```aspen
SENSITIVITY SENS1
    DEFINE R1VOL BLOCK-VAR BLOCK=R1 SENTENCE=PARAM VARIABLE=VOL
    DEFINE XBEN MOLE-FRAC STREAM=TOP SUBSTREAM=MIXED COMPONENT=BENZENE
    TABULATE 1 R1VOL COL-LABEL='R1' 'VOL'
    TABULATE 2 '100*XBEN' COL-LABEL='BENZ' 'PCT'
    VARY BLOCK-VAR BLOCK=R1 SENTENCE=PARAM VARIABLE=TEMP
    RANGE LIST=85. 90. 95. 100. 105.
```

### 3.2 Mandatory Rules (Verified)
1. **Paragraph completeness**: Every `SENSITIVITY` paragraph must contain `DEFINE` + `TABULATE` + `VARY` + `RANGE` in full. A bare `SENSITIVITY S1` stub is rejected at import.
2. **Inline `VARY` spec**: `VARY` takes the full `BLOCK-VAR` / `STREAM-VAR` specification directly—it does **not** reference a `DEFINE` alias (`VARY R1T` is invalid).
3. **`TABULATE` syntax**: Bare variable names do not require quotes (`TABULATE 1 R1VOL`), while Fortran arithmetic expressions use single quotes (`TABULATE 2 '100*(XN2+XCH4)'`).
4. **Two `RANGE` forms**: `RANGE LIST=85. 90. 95.` or `RANGE LOWER=0 UPPER=0.7 INCR=0.1`.
5. **Full-factorial multi-variable grid**: Stack multiple `VARY` + `RANGE` pairs inside the same `SENSITIVITY` block (or define multiple `SENSITIVITY` blocks) to sweep Cartesian combinations. Optional `REINIT BLOCKS=ALL STREAMS=ALL` resets each case cleanly.
6. **`SuppressDialogs = True` is mandatory**: Running a model with `SENSITIVITY` in headless COM without `SuppressDialogs = True` can hang indefinitely on a hidden modal dialog.
7. **Headless creation rule**: `.inp` import is the only reliable headless creation path; COM `NewChild('SENS1')` depends on interactive GUI dialogs and fails to materialize under `SuppressDialogs = True`. Avoid hyphens in sensitivity IDs if uncertain (`SENS1` is safest).

### 3.3 COM Result Tree Layout
Path: `\Data\Model Analysis Tools\Sensitivity\<ID>\Output`
- `SENSVAR\<case_idx>\<col_idx>`: 2D result table `[case][col]` where `col 1` = manipulated variable value and `col 2+` = `TABULATE` columns.
- `SENSVAR2\<col_idx>\<case_idx>`: transposed view `[col][case]`.
- `LINE1`..`LINE7` (from index `\2`): column header text lines.
- `VAR_UNIT\1`: manipulated variable unit string.
- `CASENO`, `CASEDESC`, `BLKSTAT`, `PER_ERROR`: per-case status metadata.

---

## 4. `OPTIMIZATION` & `DESIGN-SPEC`

### 4.1 `OPTIMIZATION` Pattern
```aspen
OPTIMIZATION OPT1
    DEFINE XB MOLE-FRAC STREAM=TOP SUBSTREAM=MIXED COMPONENT=BENZENE
    MAXIMIZE "XB"
    VARY BLOCK-VAR BLOCK=C1 SENTENCE=COL-SPECS VARIABLE=MOLE-RR
    LIMITS "0.5" "5.0"
```
- Supports `MINIMIZE` as the dual of `MAXIMIZE`, and multiple stacked `VARY` + `LIMITS` pairs (mixing block variables and stream flows).
- Can be combined with `CONSTRAINT` blocks for inequality/equality process constraints.

### 4.2 `DESIGN-SPEC` Pattern & Feasibility Physics
```aspen
DESIGN-SPEC DS1
    DEFINE XB MOLE-FRAC STREAM=TOP SUBSTREAM=MIXED COMPONENT=BENZENE
    SPEC "XB" TO "0.97"
    TOL-SPEC "0.0001"
    VARY BLOCK-VAR BLOCK=C1 SENTENCE=COL-SPECS VARIABLE=MOLE-RR
    LIMITS "1.0" "10.0"
```
- **Inline arithmetic expressions**: Simple algebraic combinations can be placed directly inside `SPEC`, e.g., `SPEC "QR1+QC2" TO "0"` (ideal for thermally coupled double-effect distillation).
- **Optional Fortran lines**: If Fortran `F` statements are used inside `DESIGN-SPEC`, place them **after** `LIMITS` (never before `SPEC`), starting code in **column 7** (`F` followed by 6 spaces).
- **COM tree path**: `\Data\Flowsheeting Options\Design-Spec\<ID>` (note singular `Design-Spec`).
- **Feasibility Bound-Hit Diagnosis**: If the converged `VARY` variable lands right on its `LIMITS` lower or upper bound (and `.rep` warns `AT ITS LOWER/UPPER LIMIT` with `PER_ERROR = 1`), the issue is usually **physical infeasibility of the manipulated variable**, not syntax! Example: at fixed low reflux ratio, varying distillate rate alone cannot exceed the pinch purity ceiling; switch `VARY` to `MOLE-RR` (or widen `LIMITS`) and it converges immediately.

---

## 5. `CALCULATOR`, `CONVERGENCE`, `PROP-TABLE` & `DISABLE`

### 5.1 Inline Fortran `CALCULATOR`
```aspen
CALCULATOR TCALC
    DEFINE FW STREAM-VAR STREAM=FEED SUBSTREAM=MIXED VARIABLE=MOLE-FLOW
    DEFINE HT BLOCK-VAR BLOCK=HEAT VARIABLE=TEMP SENTENCE=PARAM
F      HT = 500.0 + FW / 5.0
    READ-VARS FW
    WRITE-VARS HT
```
- **Strict rules**:
  1. `F` lines start Fortran code in **column 7** (`F` + 6 spaces).
  2. Place `F` lines **before** `READ-VARS` / `WRITE-VARS`.
  3. Always specify explicit execution timing (`EXECUTE BEFORE|AFTER BLOCK <B>`) when multiple calculators or recycles interact.

### 5.2 Explicit `CONVERGENCE` & Tear Control
```aspen
CONVERGENCE CV-1 WEGSTEIN
    TEAR RECYCLE
    PARAM MAXIT=100 TOL=1E-4
```
- **COM tree path**: `\Data\Convergence\Convergence\<ID>` (addressable for reading `BLKSTAT`, `MAXIT`, and tear iteration residuals).
- **Algorithm choice**:
  - **`WEGSTEIN`**: fast, low-overhead default for single or weakly coupled recycles; bound acceleration factor `q` (e.g., `-5 <= q <= 0`) if oscillating.
  - **`BROYDEN` / `NEWTON`**: preferred for tightly coupled multi-tear recycles, heat-integrated column pairs (PSD / double-effect), or nested `DESIGN-SPEC` + tear loops.
- **Tearing strategy**: Pick tear streams with stable composition/temperature (e.g., condensed distillate or liquid recycle), initialize with realistic estimates, and avoid tearing directly across high-sensitivity vapor pinch points.

### 5.3 `PROP-TABLE` (Phase Envelopes & Property Curves)
```aspen
PROP-TABLE ENV1 PTENVELOPE
    MOLE-FLOW BENZENE 0.5 / TOLUENE 0.5
    ENVELOPES VFRAC=1 0.5
    TABULATE PRINT-PLOT=YES
```
- Generates bubble/dew curves and critical points (`PCRIT_2PH`, `TCRIT_2PH`, `TMAX`, `PMAX`) cleanly in ~1–2 seconds.
- **COM output path**: `\Data\Properties\Analysis\<ID>\Output` -> `PROP_DATA\TEMP\<idx>` and `PROP_DATA\PRES\<idx>`.
- **Important caveat**: Do **not** leave `Export(4)`-generated `PROP-TABLE PURE-*` sections inside re-imported `.inp` files—they can create malformed generic nodes that stall `Run2()`. Keep only intentional `PROP-TABLE <ID> PTENVELOPE` / `PROPS` blocks when needed.

### 5.4 `DISABLE` Paragraph
Temporarily deactivate heavy analysis or optimization blocks without deleting them:
```aspen
DISABLE
    SENSITIVITY SENS1
    OPTIMIZATION OPT1
```

---

## 6. Sequential Modular (`SM`) vs. Equation-Oriented (`EO`) Mode

### 6.1 Paradigm Switch & Setup Tree
- Paradigm selector in the COM tree:
  `\Data\Setup\Sim-Options\Input\PARADIGM` — valid values: `'SM'` (default) or `'EO'`.
- Writing any invalid option string (such as `'EQUATION-ORIENTED'` or integer `1`) is rejected immediately with COM error `18` (live option-value validation).
- In `.inp`, EO solver controls live under the `EO-CONV-OPTI` paragraph; in the COM tree, EO configuration lives under `\Data\EO Configuration` (covering `EO Input`, `Aliases`, `Objective`, `Spec Groups`, `Connection`, `Ports`, `Model Options`, `Local/Global Scripts`, `Script Method`, `EO-Sensitivity`, `EO VarGrid`).

### 6.2 Practical SM -> EO Workflow & Honest Boundaries
1. **Always converge in `SM` first**: Build, preflight, and converge the flowsheet in `SM` mode so every block and stream has a physically sound initial point.
2. **Switch to `EO` only when needed**: EO excels at tightly coupled recycles, parameter reconciliation, large-scale simultaneous sensitivity/derivatives, and NLP optimization (via Open Solvers / DMO / SQP / sparse linear solvers) *after* SM initialization.
3. **Do NOT use `EngineSimulation` (ASC) on Aspen Plus flowsheets**: `IHapp.EngineSimulation` is an Aspen Custom Modeler (ACM) container—switching an Aspen Plus flowsheet to `PARADIGM = 'EO'` does **not** populate `EngineSimulation.Flowsheet` blocks/variables/equations (they remain empty or disconnect). Manage Aspen Plus EO strictly through `\Data\Setup\Sim-Options\Input\PARADIGM` and `\Data\EO Configuration`.
4. **Snapshot before switching**: Always call `aspen_session_snapshot` before altering tear methods, solver tolerances, or switching `PARADIGM = 'EO'`, so you can `aspen_session_diff` or `aspen_session_rollback` cleanly if convergence degrades.
