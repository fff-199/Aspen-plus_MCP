# Aspen Plus Unattended Simulation Playbook (9-Step Agent Workflow)

> Clean-room operational playbook for AI agents and automation engineers driving Aspen Plus
> end-to-end from process intent to physically verified deliverables.

---

## 0. Ten Operational Iron Rules

1. **Dedicated STA COM Worker**: Use Python + `pywin32` (`win32com.client.Dispatch("Apwn.Document")`) inside a single dedicated STA thread (`pythoncom.CoInitialize()`).
2. **Strict Init Ordering**: `InitFromFile2` -> `SuppressDialogs = True` -> `Visible = True` -> `Run2`. Setting `Visible` before `Init` throws COM errors; omitting `SuppressDialogs = True` causes invisible modal dialogs to hang automation indefinitely.
3. **One Init Per Document**: Never call `Init*` twice on the same `Apwn.Document`. Switch files via `Close`/`Quit` + fresh instance; reuse a warm session via `Reinit()` + `Run2()` for parametric sweeps and optimization.
4. **Non-Destructive Process Guard & Isolated Staging**: Never blindly terminate a user's open `AspenPlus.exe` GUI session unless explicitly authorized (`ASPEN_ALLOW_GLOBAL_KILL=1`). Always stage each session in its own clean, pure-ASCII temporary subdirectory so stale `$backup.bk$` or `_*.appdf` lock files never stall `InitFromFile2`/`InitFromArchive2`.
5. **Never Trust Exit Codes or Bare `PER_ERROR = 0`**: Always inspect `PER_ERROR`, `UOSSTAT2`, every block's `BLKSTAT` + `BLKMSG\1`, and exported `.rep` errors. Even `PER_ERROR = 0` is only necessary, not sufficient—Layer-4 silent physical failures (`NOASPENPCD` ideal collapse, `ENRTL-RK` missing `GMENCC`, `Ea/(R*T)` underflow, `K-STOIC` basis shift, unattached `FLUIDBED` reactions) return `PER_ERROR = 0`. Always run Step 5.5 preflight AND post-run balance closure.
6. **Windows Shell Quoting**: Avoid MSYS/Git Bash path rewriting on `/xxx` flags; prefer PowerShell or direct Python API calls.
7. **Pure-ASCII No-Space Staging Rule (COM 2038)**: Paths passed to `InitFromFile2`, `SaveAs`, and `Export` must contain only ASCII characters with no spaces and no `+`. Stage inside `ASPEN_STAGE_ROOT` and copy results to any Unicode/spaced delivery path afterward.
8. **Avoid Silent Ideal BIP Degradation**: Cold-loading `.inp` with `/ NOASPENPCD` suppresses automatic databank BIP lookup (`a_ij = b_ij = 0 => gamma_i = 1`, erasing azeotropes and LLE). Omit `/ NOASPENPCD` so Aspen loads its licensed databanks, or explicitly supply verified `PROP-DATA` `BPVAL` / `ESTIMATE` entries and verify via Step 5.5 preflight.
9. **Audit Node Names Before Blaming Numbers**: Verify you wrote/read the exact semantic COM node (e.g., `RES_TEMP` vs `TEMP_OUT`, `MOLE_BR` vs `BR`, `COEF` vs `COEF1`) before adjusting numerical tolerances.
10. **Isolate Unfamiliar Physics First**: Always validate an unfamiliar block, reaction set, or phase split on a minimal 2-block flowsheet before embedding it in a full plant with recycles.

---

## 1. End-to-End 9-Step Workflow

### Step 1 — Requirements & Component Resolution
Clarify four items (declare assumptions explicitly when the user leaves defaults):
- **Components**: Chemical names, formulas, or CAS numbers. Enforce `<= 8`-char Aspen CIDs (IDs > 8 chars are truncated in reports/trees, e.g., `ACETIC-ACID` -> `ACETIC-A`). Represent strong aqueous salts as ions (`NA+`, `CL-`, `FE+3`, `NO3-`).
- **Feed Conditions**: Total/component flow, composition basis (`MOLE-FRAC` vs `MASS-FRAC`), temperature, pressure (default 25 °C, 1.01325 bar).
- **Unit Operations & Connectivity**: Process intent mapped to standard unit blocks.
- **Target Deliverables**: Outlet compositions, conversions, duties, sensitivity grids, or optimization objectives.
- **Live Component Verification**: When unsure about databank names, declare candidates in `COMPONENTS`, load on the licensed Aspen host, and run `aspen_component_verify_live` (`DBNAME` / `ANAME`). Using CAS numbers in `COMPONENTS` (`EB 100-41-4`) avoids isomer formula-suffix conflicts during `STOIC` parsing.

### Step 2 — Property Method Selection (Mandatory User Sign-Off)
Run `aspen_property_select` and `aspen_property_explain`, then present the top 2–3 candidates, BIP requirements, and silent-failure risks for user confirmation:

| Chemical System | Recommended Method | Key Safeguard |
|---|---|---|
| General aqueous electrolytes, salts, acids/bases, salting-out | **`ELECNRTL`** | Add `CHEMISTRY` + `TRUE-COMPS=YES`; verify `K-STOIC` basis |
| Amine / acid-gas capture (`MEA`/`MDEA`/`PZ` + `CO2`/`H2S`) | **`ENRTL-RK`** | Must have `ACIDGAS` databank or explicit `GMENCC` (else PDH-only collapse) |
| High-salinity brines (> 6 molal) & multi-salt co-precipitation | **`PITZER`** / `B-PITZER` | Write ternary `GMPTPS` via COM `InsertRow(0,0)`, never `.inp` `BPVAL`/`PPVAL` |
| Polar non-ideal VLE/LLE/azeotropes (< 15 bar) | **`NRTL`** / **`NRTL-RK`** / **`UNIQUAC`** | Omit `/ NOASPENPCD` or provide verified BIPs; **never `WILSON`** for LLE/VLLE |
| Carboxylic acids (`AcOH`, `HCOOH`) with vapor dimerization | **`NRTL-HOC`** / **`UNIQ-HOC`** | Omitting HOC distorts vapor composition by > 10% |
| Hydrocarbons, syngas, LNG, high-pressure gas | **`PENG-ROB`** / **`PR-BM`** / **`RK-SOAVE`** | Verify critical properties (`Tc`, `Pc`, `omega`) for non-standard species |
| High-pressure polar + light gas | **`PSRK`** / **`PRMHV2`** / **`CPA`** | Verify functional groups / association parameters |
| Pure water / steam cycles | **`STEAMNBS`** / **`IAPWS-95`** | Pure H2O only; use `FREE-WATER=STEAMNBS` on hydrocarbon blocks |
| Solids / coal / biomass processing | **`SOLIDS`** (+ fluid method) | Match `DEF-STREAMS` (`MIXCIPSD` / `MCINCPSD`) to substreams |
| Missing standard enthalpy of formation (`DHFORM`) | Any + `PROP-DATA USRDEF` | Provide `PROP-LIST DHFORM / PVAL <CID> <val>` in declared units |

### Step 3 — Flowsheet Topology Construction
- Represent connectivity cleanly in `FLOWSHEET` (`BLOCK <B> IN=<S...> OUT=<S...>`).
- Never connect one stream directly to two downstream blocks; insert an `FSPLIT` or `DUPL`.
- Recycle loops do not require manual convergence blocks to start (Aspen auto-tears), but tightly coupled or cold-start multi-column loops should explicitly declare `CONVERGENCE <ID> WEGSTEIN / TEAR ... / PARAM MAXIT=100`.
- **Cold-start load inversion rule**: Inside recycle loops, avoid fixing absolute distillate flow (`MOLE-D`/`MASS-D`) on cold start (`D >= F` causes dry-column divergence). Specify `D:F` ratio or provide initial tear stream flows + calculation sequence.

### Step 4 — `.inp` Assembly & Strict Section Order
Assemble decks cleanly (prefer `aspen_flowsheet_compile` from typed Flowsheet IR):
```text
DYNAMICS -> IN-UNITS MET -> DEF-STREAMS -> DATABANKS -> PROP-SOURCES ->
COMPONENTS -> PROPERTIES -> FLOWSHEET -> STREAM -> BLOCK ... ->
[SENSITIVITY / DESIGN-SPEC / OPTIMIZATION / CALCULATOR / CONVERGENCE / PROP-TABLE] ->
REACTIONS (always last) -> ;
```
Key syntax checks:
- `IN-UNITS MET` (or `SI`); never `ENG` with Celsius numbers.
- No underscores `_` in `BLOCK` / `STREAM` / `SENSITIVITY` / `DEFINE` IDs (use `-`).
- `STOIC` element conservation verified before emit.
- Explicit inline unit tags on `ACT-ENERGY` (e.g., `ACT-ENERGY=50000 <kJ/mol>`) and `T-REF`.
- `CALCULATOR` Fortran `F` statements start at column 7 (`F      stmt`) and precede `READ-VARS`/`WRITE-VARS`.
- `ESTIMATE ALL` does not estimate missing NRTL pairs automatically; declare explicit `ESTIMATE` entries or load licensed databanks.

### Step 5 — Import & Parse Fault Isolation
If `InitFromFile2` throws COM 2041 ("cannot open file"), do not guess randomly—use `aspen_inp_bisect` (binary-search parse bisector) to isolate the exact offending section and sentence. Common triggers: incomplete analysis section (e.g., `SENSITIVITY` missing one of its 5 required clauses), unbalanced `STOIC`, stream fan-out, or invalid `REBOILER=KETTLE` on `RadFrac`.

### Step 5.5 — Mandatory Five-Domain Preflight Gate
Run `aspen_preflight_audit` (`aspen-cli preflight <file> --modules all`):
- `CRITICAL` (`exit 2`): Block execution; fix root cause or apply generated patch before `REACTIONS`, then re-audit.
- `WARN` (`exit 1`): Allowed to run, but disclose every warning in Step 9 delivery dossier.
- `PASS` (`exit 0`): Ready for COM open and solve.

### Step 6 — Solve & 3-Round Diagnostic Repair Loop
```text
Run2() -> inspect PER_ERROR, UOSSTAT2, and every block's BLKSTAT:
  PER_ERROR == 0 and all BLKSTAT == 0   -> CONVERGED (proceed to Step 7)
  PER_ERROR == 1 and UOSSTAT2 == 8 and all BLKSTAT == 0
                                        -> CONVERGED_WITH_INFO (translator/info note; check .rep & disclose)
  PER_ERROR == 1 and any BLKSTAT != 0   -> read \Data\Blocks\<B>\Output\BLKMSG\1 + export .rep
  PER_ERROR >= 2 or None                -> export .rep (Export type 2), parse ERRORS IN BLOCK CALCULATIONS
```
Targeted automatic repairs (up to 3 rounds before escalating to human):
- Missing enthalpy -> add `PROP-DATA USRDEF` `DHFORM`.
- Zero reaction rate in liquid `RCSTR` -> apply COM patch `\Data\Blocks\<B>\Input\PHASE = 'L'`.
- `RadFrac` divergence -> `Reinit()`, raise `MAXOL = 80`, switch `STANDARD` <-> `NEWTON`.
- `DESIGN-SPEC` hitting `LIMITS` -> widen `LIMITS` or switch manipulated `VARY` variable.
- `Export(4)` `.inp` re-import hanging `Run2()` -> strip auto-emitted `PROP-TABLE PURE-*` / `GENERIC` sections.
- Unknown obscure parameter/error -> query local Help FTS5 via `aspen_help_search` (generated locally with `aspen-cli init-help`).

### Step 7 — Structured Result Extraction & Physical Closure
- Always read verified semantic nodes:
  - Streams: `RES_TEMP`, `RES_PRES`, `TOT_FLOW\MIXED`, `MASSFLMX\MIXED`, `HMX_FLOW\MIXED`, `MOLEFRAC\MIXED\<C>`, `MOLEFLOW\MIXED\<C>`. (Do not confuse index nodes `TEMP_OUT` / `PRES_OUT` with scalar values.)
  - Blocks: `BLKSTAT`, `B_TEMP`, `QCALC`, `COND_DUTY`, `REB_DUTY`, `MOLE_RR`, `MOLE_BR`, stage profiles `B_TEMP\<stage>`.
- Run `aspen_balance_verify`: verify **Mass (< 0.1%)**, **Element/Atom (< 0.5%, mandatory for reactive/RGibbs systems)**, and **SI Energy in Watts (< 2.0%)**.
- When calling `Export(4, path)` (`.inp` summary), note it writes asynchronously—poll file size until stable before closing the session.

### Step 8 — Analysis, Parametric Sweeps & Optimization
- Use native `SENSITIVITY` (including multi-`VARY` Cartesian grids—never `CASE-STUDY`), `DESIGN-SPEC`, `OPTIMIZATION`, `CALCULATOR`, and `PROP-TABLE` when self-contained inside `.inp`/`.bkp`.
- Use warm-session Python SDK (`sweep_parameters` / `optimize_de`) when you need JSONL checkpoint/resume, custom AST-safe multi-term objectives, or external SciPy optimization.
- **Kinetic calibration trap (`Damkohler` clamping)**: If a reactor is already at chemical equilibrium (`Da >> 1`), perturbing `PRE-EXP` produces near-zero response. Lower `PRE-EXP` into the kinetically controlled regime (`Da ~ 0.1–1`) before calibrating kinetics.

### Step 9 — Reproducible Delivery Bundle
Use `aspen_deliver_bundle` to package:
1. Solved `.bkp` (ASCII authoritative archive usable in GUI);
2. Clean `.inp` (with `PROP-TABLE PURE-*` stripped);
3. Full `.rep` text report;
4. Stream & Block CSVs + multi-sheet Excel workbook (`Streams`, `Blocks`, `Balances`);
5. `AUDIT_AND_ASSUMPTIONS_DOSSIER.md` explicitly recording property method, preflight findings, physical balance closure, and all engineering assumptions/defaults.

---

## 2. Three-Step Method for Unfamiliar Unit Blocks

When encountering a less common unit operation block:
1. Run `aspen_schema_lookup` (after `aspen-cli init-index` on your licensed install) to inspect the exact `Block<Type>.xml` input/output parameter names.
2. Check `aspen_block_recipe` and `aspen_help_search` (after `aspen-cli init-help`) for required sentences and port conventions.
3. Validate the block on a minimal 1- or 2-block test flowsheet via `aspen_inp_bisect` + Step 6 before integrating into the main plant.
