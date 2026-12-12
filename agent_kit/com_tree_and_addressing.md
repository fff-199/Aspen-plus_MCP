# Aspen Plus COM `\Data` Tree, Hidden Nodes & Table Addressing Guide

> Clean-room practical reference for navigating, reading, and mutating the Aspen Plus
> `Apwn.Document` `\Data` hierarchy safely without blind enumeration errors.

---

## 1. The 24 Top-Level `\Data` Tree Domains

Every Aspen Plus model lives in a single hierarchical tree rooted at `\Data`:

| Domain | Engineering Role |
|---|---|
| `Pure Databanks` / `Other Databanks` | Active databank list for component resolution (`DBNAME`) |
| `Components` | Component specifications (`DBNAME`, `ANAME`), molecular structures, assay/pseudocomponents |
| `Properties` | Property methods (`Property Methods`), binary/electrolyte parameters (`Parameters`), `Prop-Sets`, `Analysis` (`PROP-TABLE`), estimation/regression |
| `Flowsheet` | Global flowsheet metadata, `Def-Streams`, custom forms |
| `Streams` | Material, heat, and work streams (`Input`, `Output`, `Ports`, `Connections`) |
| `Blocks` | Unit operation blocks (`Input`, `Output`, `Ports`, `Connections`, `Subobjects`, `CC Nodes`) |
| `Reactions` | Kinetic reaction sets (`Reactions\<ID>`) and electrolyte equilibria (`Chemistry\<ID>`) |
| `Convergence` | Tear streams and convergence blocks (`Convergence\<ID>`) |
| `Flowsheeting Options` | `Design-Spec`, `Calculator`, `Transfer`, `Balance` |
| `Model Analysis Tools` | `Sensitivity`, `Optimization`, `Constraint`, `Data-Fit` |
| `Setup` | Simulation options (`Sim-Options\Input\PARADIGM` = `'SM'` or `'EO'`), units, report options |
| `Results Summary` | Run status (`Run-Status\Output\PER_ERROR`, `UOSSTAT2`), stream/block summaries |
| `EO Configuration` | Equation-Oriented solver options and connections |
| `Sensors` / `Controllers` / `Dynamic Configuration` | Dynamics & control objects |
| `Unit Procedures` / `Utilities` / `Costing` | Batch procedures, utilities, economic evaluation |
| `PSV*` / `Data-Service` / `Train-Set` | Relief sizing, external data links, operator training |

---

## 2. Critical Hidden-Node Mechanism

- **Trap**: Iterating `node.Elements` **silently skips hidden nodes** (nodes with attribute `HAP_ISHIDDEN = 47`). For example, enumerating `\Data\Blocks\R1` shows `Output`, `Ports`, `Connections`, `CC Nodes`, etc., while `\Data\Blocks\R1\Input` (which holds hundreds of flat block input parameters) is **invisible to `Elements`**.
- **Rule**:
  - `Elements` enumeration is reliable for **visible** `Output`, `Ports`, `Connections`, and top-level containers (`\Data\Blocks`, `\Data\Streams`).
  - To inspect or write `Input` nodes (blocks, streams, reactions, property methods), always use direct `tree.FindNode(path)` guided by your local `Engine\Dat\*.xml` schema index (`aspen-cli init-index`).

---

## 3. Block Model Type & Essential COM Node Attributes

- **Block model type**: On Aspen Plus V14 COM, `\Data\Blocks\<B>.Value` is an empty string `""`. The true block model type (e.g., `'RadFrac'`, `'RCSTR'`, `'HeatX'`) is stored in **`node.AttributeValue(6)`** (`HAP_RECORDTYPE = 6`).
- **Units**: Read unit strings via `node.UnitString`. When writing values with explicit units, call `node.SetValueUnitAndBasis(value, unit_str, None)` and always verify readback `node.Value` and `node.UnitString`.
- **Library choice**: Prefer `pywin32` (`win32com.client.Dispatch("Apwn.Document")`) for runtime tree reads/writes (direct property access, clean COM error reporting).

---

## 4. The Four Table Addressing Patterns (Keys = Semantic Names, Not Indices)

Aspen Plus multidimensional tree tables are addressed by **semantic string keys**, not 0-based array positions:

| Table Pattern | Canonical COM Path | Example |
|---|---|---|
| **1. Stage / Profile Table** | `\Data\Blocks\<B>\Output\<VAR>\<stage>` | `\Data\Blocks\C1\Output\B_TEMP\1` (top stage temperature) |
| **2. Substream / Component Table** | `\Data\Streams\<S>\Output\<VAR>\<substream>\<comp>` | `\Data\Streams\TOP\Output\MOLEFRAC\MIXED\BENZENE` |
| **3. Sensitivity Result Table** | `\Data\Model Analysis Tools\Sensitivity\<ID>\Output\SENSVAR\<case>\<col>` | `\...\SENSVAR\1\2` (`SENVAR2` is the transposed view) |
| **4. Scalar Input / Output** | `\Data\Blocks\<B>\Input\<PARAM>` | `\Data\Blocks\R1\Input\PHASE` = `'L'` |

### High-Frequency Addressing Pitfalls
1. **Stream truth nodes vs. index nodes**:
   - Read stream temperature, pressure, molar flow, mass flow, and enthalpy flow from `RES_TEMP`, `RES_PRES`, `TOT_FLOW\MIXED`, `MASSFLMX\MIXED`, and `HMX_FLOW\MIXED`.
   - Avoid reading bare `TEMP_OUT` / `PRES_OUT` on container nodes—they can return integer dimension/index counts rather than physical scalars.
2. **Block pressure profile vs. outlet pressure**:
   - `\Data\Blocks\<B>\Output\B_PRES.Value` on multi-point blocks (e.g. `RPLUG`, `RADFRAC`) returns an array count; read per-point values `\B_PRES\<idx>` or the outlet stream's `RES_PRES`.
3. **RadFrac boilup ratio**:
   - Read molar boilup ratio at `\Data\Blocks\<B>\Output\MOLE_BR` (not `BR`).
4. **Fluidized bed minimum fluidization velocity**:
   - Read $u_{mf}$ at `\Data\Blocks\<B>\Output\VELOCITY` (not `UMF`).
5. **Component 8-character truncation**:
   - Component IDs longer than 8 characters are truncated in tree subkeys and `.rep` tables (`ACETIC-ACID` -> `ACETIC-A`). Keep every component ID `<= 8` characters.
6. **Topology discovery**:
   - Fastest authoritative topology read: `\Data\Streams\<S>\Ports\SOURCE` and `\Data\Streams\<S>\Ports\DEST` (or `Output\FULLSOURCE` / `Output\FULLDEST`), cross-checked with `\Data\Blocks\<B>\Connections`.

---

## 5. COM Write Constraints & Special Tables

1. **Intermediate (outlet) stream read-only rule**:
   - Writing `TEMP` or `PRES` onto a stream that is the outlet of an upstream block raises COM error 10 (`AE_UNDERSPEC` / read-only, because upstream thermodynamics dictates outlet state). Only feed streams (no `SOURCE` block) or tear-stream initial guesses accept state writes.
2. **`RSTOIC` reactant vs. product dual-table isolation**:
   - In COM, `RSTOIC` separates reactant and product stoichiometric coefficients into two distinct tables:
     - Reactants (negative values): `\Data\Blocks\<B>\Input\COEF\<rxn>\<comp>\<substream>`
     - Products (positive values): `\Data\Blocks\<B>\Input\COEF1\<rxn>\<comp>\<substream>`
   - Writing a product into `COEF` triggers a mass-balance rejection error. Fractional conversion lives at `\Input\CONV\<rxn>` and key component at `\Input\KEY_CID\<rxn>`.
3. **Pitzer ternary `GMPTPS` row insertion**:
   - `.inp` `BPVAL`/`PPVAL` fails or drops `CID2B`. Insert rows via COM on `\Data\Properties\Parameters\Electrolyte Pair\GMPTPS-1\Input\{CID1A,CID2A,CID2B,UVALUE}\GMPTPS` calling `.Elements.InsertRow(0, 0)` on `CID1A` first, then setting `.Elements.Item(0).Value` across all four columns.
4. **Creating new blocks / analysis objects**:
   - Calling COM `NewChild` for analysis objects (`SENSITIVITY`, `DESIGN-SPEC`, `OPTIMIZATION`) or blocks often leaves them `UNDERSPEC` because interactive GUI wizards are bypassed. Always create structural objects in `.inp` text, load via `InitFromFile2`, and use COM for numeric parameter sweeps and patches.
5. **`Export(4)` asynchronous flush**:
   - `app.Export(4, stage_inp_path)` flushes asynchronously; always poll file size until unchanged across consecutive intervals before calling `Close()`/`Quit()`, and strip any auto-emitted `PROP-TABLE PURE-*` / `GENERIC` sections before re-importing.
