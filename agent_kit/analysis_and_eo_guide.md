# Analysis Tools, Convergence Control & Equation-Oriented (EO) Guide

> Clean-room guide to Aspen Plus `SENSITIVITY`, `DESIGN-SPEC`, `OPTIMIZATION`, `CALCULATOR`,
> `CONVERGENCE`, `PROP-TABLE`, and Sequential Modular (SM) vs. Equation-Oriented (EO) operation.

## 1. Native Analysis Tools vs. External Python Loops

| Need | Best Approach | Why |
|---|---|---|
| 1D / 2D regular parametric grid inside a single `.inp` | Native **`SENSITIVITY`** (single or multi-`VARY`) | Runs natively in one `Run2()`, results read via `aspen_results_sensitivity` |
| Single-variable feedback target (`x_D = 0.995`) | Internal block `SPEC`/`VARY` (RadFrac) or flowsheet **`DESIGN-SPEC`** | Fast secant/Broyden root finding inside solver |
| Multi-variable global / non-smooth / checkpointed optimization | **Warm-session Python SDK** (`sweep_parameters` / `optimize_de`) | Resume from JSONL checkpoint, AST-safe custom objectives, zero `.inp` rebuild overhead |
| Multi-case table (`CASE-STUDY`) | **Never use `CASE-STUDY` (Dead-End #7)** | Parsed without error but not executed; replace with multi-`VARY` `SENSITIVITY` |

## 2. Verified Analysis Block Patterns

### Multi-Variable `SENSITIVITY` Grid
Stack multiple `VARY` + `RANGE` pairs inside one `SENSITIVITY` block to evaluate their full Cartesian product:
```aspen
SENSITIVITY S-GRID
    DEFINE X-TOP MOLE-FRAC STREAM=DIST COMPONENT=BENZENE
    DEFINE Q-REB BLOCK-VAR BLOCK=C1 VARIABLE=REB-DUTY SENTENCE=RESULTS
    TABULATE 1 "X-TOP" COL-LABEL="x_Benzene"
    TABULATE 2 "Q-REB" COL-LABEL="Q_Reb"
    VARY BLOCK-VAR BLOCK=C1 VARIABLE=BASIS-RR SENTENCE=COL-SPECS
    RANGE LOWER="1.5" UPPER="3.5" INCR="0.5"
```

### `DESIGN-SPEC` Rules
- Write simple arithmetic combinations directly inside `SPEC`:
  ```aspen
  SPEC "QR1+QC2" TO "0"
  TOL-SPEC "0.01"
  ```
- If Fortran `F` statements are needed inside `DESIGN-SPEC`, place them **after** `LIMITS` (never before `SPEC`), starting code in column 7 (`F      ...`).
- **Bound-hit diagnosis**: If `.rep` reports `AT ITS LOWER/UPPER LIMIT`, the target lies outside the feasible `LIMITS` window—widen bounds or choose a more sensitive manipulated variable.

### `CALCULATOR` Rules
- Fortran statements (`F      Y = 2.0 * X`) **must** start at column 7 (i.e., `F` followed by 6 spaces).
- Declare every read/write variable cleanly in `DEFINE`, `READ-VARS`, and `WRITE-VARS`, and verify execution order (`EXECUTE BEFORE|AFTER BLOCK <B>`).

### `CONVERGENCE` & Tear Streams
- For recycle loops that stall at default `MAXIT=30`, declare an explicit `CONVERGENCE` block:
  ```aspen
  CONVERGENCE CV-1 WEGSTEIN
      TEAR REC1 / REC2
      PARAM MAXIT=100 TOL=1E-4
  ```
- Use `WEGSTEIN` for single or weakly coupled recycles; switch to `BROYDEN` or `NEWTON` for tightly coupled multi-tear / heat-integrated loops.

### `PROP-TABLE` & `DISABLE`
- Use `PROP-TABLE <ID> PTENVELOPE` to generate phase envelopes; avoid leaving `Export(4)`-generated `PROP-TABLE PURE-*` tables in re-imported `.inp` files (`aspen-auto` strips them automatically on open).
- Use `DISABLE` (`DISABLE / SENSITIVITY S-1`) to temporarily turn off heavy analysis blocks without deleting their definitions.

## 3. Sequential Modular (SM) vs. Equation-Oriented (EO) Mode

- **Default workflow**: Always build, preflight, converge, and validate mass/atom/energy balances in **Sequential Modular (`SM`)** mode first.
- **Switching to `EO` mode**:
  - Do **not** attempt to use dormant `ASC` / `EngineSimulation` COM interfaces (Dead-End #3).
  - Switch an already-converged SM model via COM tree: `\Data\Setup\Sim-Options\Input\PARADIGM = 'EO'`, then run `Reinit()` / `Run2()`.
  - EO shines for tightly coupled recycles, large-scale sensitivity derivatives, reconciliation, and NLP optimization once a good SM initial point exists.
- **Safe experimentation**: Before modifying solver tolerances, tear methods, or switching to EO, capture a named snapshot (`aspen_session_snapshot`), compare changes (`aspen_session_diff`), and roll back cleanly (`aspen_session_rollback`) if convergence degrades.
