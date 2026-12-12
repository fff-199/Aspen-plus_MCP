# Aspen Plus Agent Mental Model

## 1. Essence in One Sentence
Aspen Plus = **A Tree-Centered Process Database (`\Data` domains)** + **A Rigorous Process Simulation Engine** + **A COM Automation & `.inp` Text Contract (`Apwn.Document`)**.

## 2. Five-Layer Runtime Architecture
1. **Client Layer**: Python `pywin32` (`Dispatch("Apwn.Document")`), MCP, CLI, SDK.
2. **Automation Host Layer**: `AspenPlus.exe` COM LocalServer exposing the `\Data` hierarchical tree.
3. **Simulation Engine Layer**: Sequential Modular (SM) and Equation-Oriented (EO) solvers, physical property routines, equilibrium & rate-based column kernels, reactors, and solids/PSD unit models.
4. **Linear/Nonlinear Solver Layer**: Inside-Out, Newton, Broyden, Wegstein, sparse linear solvers.
5. **Schema Data Layer**: Local `Engine\Dat\*.xml` variable definitions (indexable locally via `aspen-cli init-index`).

## 3. Four-Layer Thermodynamic Property Architecture
1. **OptionSet Routing**: Choice of vapor EOS, liquid activity coefficient model, Henry components, and `KOP` option codes.
2. **Databank Layer**: Licensed Aspen pure-component and binary databanks (`APV140 PURE40`, `APV120 PURE38`, `APV110 PURE37`, etc.).
3. **Silent Degradation Mechanics**: Missing binary interaction parameters (BIPs) silently fall back to ideal mixing (`gamma = 1`, azeotropes vanish); missing EOS critical parameters or missing electrolyte `GMENCC` pairs degrade accuracy **with `PER_ERROR = 0`**.
4. **Text Override Layer (`.inp` `PROP-DATA` / `ESTIMATE`)**: Cold-loading `.inp` with `/ NOASPENPCD` disables automatic databank BIP lookup; either omit `/ NOASPENPCD` or inject explicit `PROP-DATA` / `ESTIMATE ... UNIFAC` lines and verify via Step 5.5 preflight.

## 4. Four-Layer Error Philosophy
| Layer | Signal | Typical Cause | Remedy |
|---|---|---|---|
| **1. Parse** | COM 2041 / COM 2038 | Incomplete `.inp` paragraph, unbalanced `STOIC`, stream feeding 2 blocks, non-ASCII/space path | Pure-ASCII staging + `.inp` syntax guard + `aspen_inp_bisect` |
| **2. Write** | COM 18 / COM 10 / `PROP-TABLE` hang | Invalid option string, uninitialized node, `Export(4)` `PROP-TABLE PURE-*` | Check schema dictionary + strip `PROP-TABLE PURE-*` |
| **3. Runtime** | `PER_ERROR != 0` + `.rep` ERRORS | Missing enthalpy (`DHFORM`), divergence, wrong phase (`PHASE='V'` on liquid RCSTR) | Parse `.rep` + check `UOSSTAT2==8` & `BLKSTAT==0` + 3-round repair |
| **4. Silent Physical** | **`PER_ERROR == 0` yet physically wrong!** | Missing BIP (`NOASPENPCD`), `ENRTL-RK` PDH-only, `K-STOIC` basis shift, unattached `FLUIDBED` reactions, Pitzer `.inp BPVAL` dropping `CID2B` | **Mandatory Step 5.5 Preflight + Post-run Mass/Atom/Energy Balance** |

## 5. Chemical Engineering Core ("Three Transfers & One Reaction")
Never treat Aspen Plus as a black-box syntax puzzle; always verify physics across:
- **Momentum Transfer**: pressure drop, Ergun packed beds, tray hydraulics (Bennett-83 / Fair-61 flooding/weeping/downcomer backup), cyclone velocity envelope.
- **Heat Transfer**: latent-heat scaling, approach temperatures, condenser/reboiler duties, adiabatic reaction thermal feedback.
- **Mass Transfer**: equilibrium stages (MESH) vs. rate-based non-equilibrium films (RateSep MERQ, Onda-68/BRF-85/Chilton-Colburn).
- **Reaction Engineering**: element/atom conservation, kinetics concentration basis (`MASSFRAC` vs `MOLARITY`), phase (`PHASE='L'`), catalyst weight, equilibrium clamping.
