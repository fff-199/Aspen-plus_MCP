# Distillation, Hydraulics & Rate-Based Column Engineering Guide

> Clean-room practical guide for rigorous `RadFrac`, complex thermally coupled columns,
> 3-phase VLLE decanters, tray hydraulics (Bennett-83 / Fair-61), and rate-based (`RateSep`) columns.

## 1. Rigorous `RadFrac` Fundamentals

### Degrees of Freedom (DOF)
- Standard column (condenser + reboiler): **2 specifications** in `COL-SPECS` (e.g., `MOLE-D` + `MOLE-RR`, or `D:F` + `MOLE-RR`, or `B:F` + `Q-REB`).
- **Thermally coupled / stripper / rectifier columns**:
  - `COL-CONFIG CONDENSER=TOTAL REBOILER=NONE` (rectifier / no reboiler) -> **DOF = 1** (supply only 1 spec, e.g., `MOLE-D`).
  - `COL-CONFIG CONDENSER=NONE` (stripper / no condenser) -> **DOF = 1**.
  - **Dead-End #11**: Never write `REBOILER=KETTLE` on `RadFrac` in `.inp` (omit `REBOILER` for the default kettle reboiler).

### Column Design Specs & Convergence Tuning
- Prefer internal `RadFrac` `SPEC` / `VARY` over outer flowsheet `DESIGN-SPEC` when targeting distillate purity or bottoms recovery:
  ```aspen
  SPEC 1 MOLE-FRAC 0.995 COMPS=BENZENE STREAMS=DIST
  VARY 1 MOLE-RR 0.5 10.0
  ```
- If `RadFrac` stalls on non-ideal/azeotropic columns:
  1. Run `Reinit()` to clear stale profiles;
  2. Increase outer loop iterations (`\Data\Blocks\<B>\Input\MAXOL = 80`);
  3. Switch convergence algorithm (`STANDARD` Inside-Out <-> `NEWTON` / `SUM-RATES` for strongly non-ideal or reactive systems).
- Always check `\Data\Blocks\<B>\Output\MOLE_BR` (molar boilup ratio), `COND_DUTY`, `REB_DUTY`, and stage temperature profiles (`B_TEMP\<stage>`) for isothermal pinch zones or temperature inversions.

## 2. Complex Distillation Pitfalls (Pressure-Swing & Double-Effect)

1. **Azeotrope disappearance (`NOASPENPCD` trap)**:
   If an `.inp` uses `DATABANKS ... / NOASPENPCD` without explicit `NRTL`/`UNIQUAC` binary parameters, activity coefficients collapse to `gamma = 1` (`PER_ERROR = 0`!). Pressure-swing distillation (e.g., THF-water) then loses its azeotrope completely. Always pass `aspen_preflight_audit` before trusting results.
2. **Multi-tear recycle cold starts**:
   Dual-column recycles (pressure-swing or heat-integrated double-effect columns) starting from zero initial tear estimates often exceed default `MAXIT=30`. Explicitly add:
   ```aspen
   CONVERGENCE CV-1 WEGSTEIN
       TEAR REC-STREAM-1 / REC-STREAM-2
       PARAM MAXIT=100
   ```
3. **Heat-integration duty matching (`Q_reb1 + Q_cond2 = 0`)**:
   In flowsheet `DESIGN-SPEC`, write the arithmetic expression directly inside `SPEC`:
   ```aspen
   SPEC "QR1+QC2" TO "0"
   ```
   (Avoid placing `F` Fortran lines ahead of `SPEC`/`LIMITS`, which fails `.inp` parsing.)

## 3. Three-Phase VLLE & Internal Decanters

- **Hard rule (Dead-End #10)**: Never use `WILSON` for LLE, VLLE, `DECANTER`, or `EXTRACT`. Use `NRTL` or `UNIQUAC` with LLE-validated binary parameters (`NRTL-2` / `UNIQ-2` when VLE and LLE require separate datasets).
- Verify liquid-liquid splitting explicitly on a standalone `DECANTER` block before embedding an internal decanter into `RadFrac`.
- Check organic reflux vs. aqueous water-draw split ratios and monitor for dry stages or phase disappearance across stages.

## 4. Tray Hydraulics (Bennett-1983 & Fair-1961)

- Use **Fair (1961)** jet-flood capacity factor `C_sb(F_lv, tray_spacing, surface_tension)` and **Bennett, Agrawal & Cook (1983)** froth aeration factor `phi_e` & clear-liquid height `h_cl` to bound safe tray operation:
  - **Jet flood limit**: design <= 80% of flooding vapor flow `Q_v,flood`.
  - **Downcomer backup / choke**: design <= 85% downcomer liquid capacity.
  - **Weeping limit**: maintain hole kinetic factor `F_h` above minimum weeping threshold.
- **Data provenance rule**: Hydraulics conclusions (`flood %`, `in_safe_envelope`) are valid **only** when actual column diameter, tray spacing, and vapor/liquid volumetric flows are supplied or parsed from tray-rating results. If `.rep` lacks tray-rating geometry, treat `aspen_diag_hydraulics` output (`INSUFFICIENT_DATA`) as an illustrative reference envelope only.

## 5. Rate-Based Distillation (`RateSep`)

- Equilibrium stages (`MESH`) assume phase equilibrium on every stage and rely on empirical stage efficiencies. For chemically reactive absorption (e.g., amine CO2/H2S capture) or kinetically controlled mass transfer, enable rate-based modeling (`MERQ` equations with film discretization):
  - Specify real column internals (packing type/size or tray geometry + diameter) so interfacial area and holdup are physically meaningful.
  - Select published mass-transfer / interfacial-area correlations appropriate to internals (e.g., **Onda-1968** for random packing, **Bravo-Rocha-Fair** for structured packing, **Chilton-Colburn** analogy for heat transfer).
  - Verify film discretization (`LIQ-FILM=DISCRXN` for fast liquid reactions) and check dimensionless numbers (`Re`, `Sc`, Hatta number) alongside overall mass and energy closure.
