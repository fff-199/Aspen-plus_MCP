# Aspen Plus Agent Mental Model & Simulation Lifecycle

> High-level architectural model, end-to-end simulation lifecycle, four-layer thermodynamic & error taxonomy, and "Three Transfers & One Reaction" chemical engineering anchor for autonomous Aspen Plus agents.

---

## 1. Essence in One Sentence
Aspen Plus = **A Tree-Centered Process Database (`\Data` domains)** + **A Rigorous Sequential-Modular & Equation-Oriented Simulation Engine** + **A Dual Text (`.inp`) & COM (`Apwn.Document`) Automation Contract**.

---

## 2. Five-Layer Runtime Architecture
1. **Client Layer**: Python `pywin32` (`Dispatch("Apwn.Document")`), MCP Server (`aspen-mcp`), CLI (`aspen-cli`), and Python SDK (`aspen_auto`).
2. **Automation Host Layer**: `AspenPlus.exe` COM LocalServer exposing the hierarchical `\Data` tree, `.Value` / `.AttributeValue(...)` accessors, and `InitFromFile2` / `InitFromArchive2` / `Run2` / `SaveAs` / `Export` lifecycle methods.
3. **Simulation Engine Layer**: Sequential Modular (`SM`) and Equation-Oriented (`EO`) flowsheet executives, physical property routing, equilibrium & rate-based column kernels (`RADFRAC` / `RateSep`), 7+ classical and multiphase reactors, and solids/PSD/nonconventional unit models.
4. **Linear/Nonlinear Solver Layer**: Inside-Out, Newton-Raphson, Broyden, Wegstein, SQP, ODE/DAE integrators, and sparse linear solvers.
5. **Local Schema & Help Layer**: Local Aspen `Engine\Dat\*.xml` variable definitions (indexed via `aspen-cli init-index`) and local Aspen HTML Help (indexed into FTS5 + local KOP dictionary via `aspen-cli init-help`).

---

## 3. Complete Lifecycle of One Headless Simulation

Understanding each transition prevents hangs, stale state, and misdiagnosed failures:

| Stage | Action | What Happens Under the Hood | Failure Modes & Safeguards |
|---|---|---|---|
| **0. Source** | Author or mutate `.inp` text (or start from `.bkp` archive) | `.inp` is plain-text source code for the flowsheet, topology, reactions, and analysis tools. | Keep files in a **pure-ASCII path** with no spaces; strip any `Export(4)` `PROP-TABLE PURE-*` blocks before re-import. |
| **1. Activation** | `Dispatch("Apwn.Document")` + `SuppressDialogs = True` | Launches or binds an isolated COM automation host process. | **Always set `SuppressDialogs = True` immediately** (otherwise sensitivity/warning dialogs block headless sessions forever). |
| **2. Ingestion** | `InitFromFile2(inp)` or `InitFromArchive2(bkp)` | Input translator parses `.inp` paragraphs into the `\Data` tree (or restores binary/archive state from `.bkp`). | Parse errors raise COM `2041` / `2038` with generic messages; isolate with `aspen_inp_bisect` (binary search over paragraphs). Isolate each `.bkp` run in a clean staging subdir to avoid `$backup.bk$` recovery locks. |
| **3. Tree Mutation** | COM `FindNode(...).Value = ...` / `InsertRow(...)` | Edits parameters directly in memory (live option-value checks raise COM `18` on invalid enum strings). | Use COM for fields that `.inp` cannot express cleanly (`RCSTR PHASE='L'`, `R_D_CBASIS`, `GMPTPS`, `OPCODE` KOP slots, `PARADIGM='EO'`). |
| **4. Preflight** | Run Step 5.5 static/physical preflight (`aspen_preflight_audit`) | Checks databanks, BIP coverage, electrolyte/reactor/solids/distillation traps **before** running the engine. | Catches Layer 4 silent failures that `Run2()` would happily pass with `PER_ERROR = 0`. |
| **5. Execution** | `Engine.Run2()` (with optional `Reinit()` after structural changes) | Executes flowsheet sequence, tear loops, column/reactor/flash kernels, and native analysis tools. | Guard with a hard timeout; on timeout call `Engine.Stop()` and terminate stale worker PIDs cleanly. |
| **6. Status Triage** | Check `UOSSTAT2`, `BLKSTAT`, `PER_ERROR`, and `.rep` | Engine records run completion (`UOSSTAT2 == 8`), per-block status (`BLKSTAT == 0`), and translator/runtime messages. | Do **not** reject `PER_ERROR == 1` blindly when `UOSSTAT2 == 8` and all `BLKSTAT == 0` (harmless translator `INFO` sets `PER_ERROR = 1`). |
| **7. Extraction & Persistence** | Read stream/block/profile outputs, `Export(4)` / `SaveAs(.bkp)` | Reads computed `\Output` nodes and flushes `.rep` / `.inp` / `.bkp` to disk. | Remember `Export(4)` can flush asynchronously (poll until file size stabilizes); verify mass, atom, and energy balances before accepting results. |
| **8. Teardown** | `Close()` + COM release | Releases file handles and exits the automation host cleanly. | Never leave orphaned `AspenPlus` processes holding staging directory locks. |

---

## 4. Four-Layer Thermodynamic Property Architecture
1. **OptionSet Routing**: Choice of vapor EOS, liquid activity-coefficient model, Henry components, electrolyte framework, and `KOP` option codes.
2. **Databank Layer**: Licensed Aspen pure-component and binary databanks (`APV140 PURE40`, `APV120 PURE38`, `APV110 PURE37`, etc.).
3. **Silent Degradation Mechanics**: Missing binary interaction parameters (BIPs) silently fall back to ideal mixing ($\gamma_i = 1$, azeotropes vanish); missing EOS critical parameters or missing electrolyte `GMENCC` pairs degrade accuracy **with `PER_ERROR = 0`**.
4. **Text Override Layer (`.inp` `PROP-DATA` / `ESTIMATE`)**: Cold-loading `.inp` with `/ NOASPENPCD` disables automatic databank BIP lookup; either omit `/ NOASPENPCD` or inject explicit `PROP-DATA` / `ESTIMATE` entries and verify via preflight.

---

## 5. Four-Layer Error Philosophy
| Layer | Signal | Typical Cause | Remedy |
|---|---|---|---|
| **1. Parse** | COM `2041` / `2038` | Incomplete `.inp` paragraph, unbalanced `STOIC`, stream feeding 2 blocks, `REBOILER=KETTLE`, non-ASCII/space path | Pure-ASCII staging + `.inp` syntax guard + `aspen_inp_bisect` |
| **2. Write** | COM `18` / `10` / `PROP-TABLE` stall | Invalid option string, uninitialized row/node, `Export(4)` `PROP-TABLE PURE-*` | Check schema dictionary (`aspen_schema_lookup`) + strip `PROP-TABLE PURE-*` |
| **3. Runtime** | `UOSSTAT2 != 8` / `BLKSTAT != 0` / `.rep` `ERRORS` | Missing `DHFORM`, column/tear divergence, wrong `RCSTR` phase (`'V'`), `DESIGN-SPEC` bound hit | Parse `.rep` + inspect `BLKSTAT` + apply domain repair playbook (max 3 rounds) |
| **4. Silent Physical** | **`PER_ERROR == 0` & `BLKSTAT == 0`, yet physically wrong!** | Missing BIP (`NOASPENPCD`), `ENRTL-RK` PDH-only fallback, `K-STOIC` basis shift, Arrhenius $E_a/RT$ underflow, unattached `FLUIDBED` reaction, Pitzer `.inp` `BPVAL` dropping `CID2B`, `RGIBBS` unwanted side reactions | **Mandatory Step 5.5 Preflight + Post-run Mass, Atom, Energy & Hydraulic Balance** |

---

## 6. Chemical Engineering Core ("Three Transfers & One Reaction")
Never treat Aspen Plus as a black-box syntax puzzle; always validate physical closure across all four pillars:
- **Momentum Transfer**: pressure drop, Ergun packed beds (`150` / `1.75`), tray hydraulics (Bennett-83 / Fair-61 flooding, weeping, downcomer backup, jet flood), cyclone inlet velocity envelope, fluidized-bed $u_{mf}$ / $u_t$ / distributor drop.
- **Heat Transfer**: latent-heat scaling (Watson), heat-exchanger minimum approach $\Delta T$, condenser/reboiler duties, adiabatic/exothermic temperature rise, thermally coupled column heat balance ($Q_R + Q_C = 0$).
- **Mass Transfer**: equilibrium stages (MESH, 3-phase VLLE + Michelsen TPD) vs. rate-based non-equilibrium films (`RateSep` MERQ, Onda-68 / BRF-85 / Billet-93 / Chilton-Colburn, high-Hatta `DISCRXN` film discretization).
- **Reaction Engineering**: element/atom conservation (mandatory for `RGIBBS`/`RYIELD`/`RSTOIC`), kinetic concentration basis (`MASSFRAC` vs `MOLARITY` vs `MOLEFRAC`), phase (`PHASE='L'`), catalyst loading (`CATWT`), and Damkohler ($Da$) equilibrium-clamping awareness.
