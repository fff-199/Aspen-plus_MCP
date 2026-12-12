# Aspen Plus Iron Rules & Confirmed Dead Ends

## Ten Iron Rules (Violating Any = Hang, Crash, or Wrong Physics)
1. **COM Dispatch**: On Windows, use Python + `pywin32` (`win32com.client.Dispatch("Apwn.Document")`) inside a single dedicated STA worker thread.
2. **Strict Init Order**: `InitFromFile2` -> `SuppressDialogs = True` -> `Visible = True` -> `Run2`.
3. **One Init Per Document**: Never re-init an open `Apwn.Document`; close/quit to switch files (reuse warm sessions via `Reinit` + `Run2` for parameter sweeps).
4. **Non-Destructive Process Safety & Clean Staging**: Never blindly kill a user's open GUI session without explicit consent (`force_kill_existing=True` or `ASPEN_ALLOW_GLOBAL_KILL=1`). Always stage each session in a fresh isolated pure-ASCII subdirectory to prevent `$backup.bk$` / `_*.appdf` locks.
5. **Never Trust Exit Codes or Bare `PER_ERROR=0`**: Check `PER_ERROR`, `UOSSTAT2`, all `BLKSTAT`, `.rep` ERRORS, AND mandatory Step 5.5 Preflight + Mass/Atom/Energy conservation.
6. **Shell Quoting**: On Windows Git Bash, use PowerShell or avoid MSYS slash-rewriting when passing Windows flags.
7. **Pure-ASCII No-Space Path Rule (COM 2038)**: `InitFromFile2`, `SaveAs`, and `Export` paths MUST NOT contain non-ASCII characters, spaces, or `+`. Stage inside `ASPEN_STAGE_ROOT` (default `%TEMP%\aspen_auto_stage`) and copy results back transparently.
8. **Avoid Silent Ideal Degradation**: Cold `.inp` with `/ NOASPENPCD` zeroes missing BIPs (`gamma=1`). Omit `/ NOASPENPCD` so Aspen loads its licensed databanks, or run `aspen_preflight_audit` and supply explicit `PROP-DATA` / `ESTIMATE ... UNIFAC`.
9. **Verify Semantic Target Before Blaming Numbers**: Distinguish scalar leaves (`RES_TEMP`, `RES_PRES`) from substream/stage table nodes (`MASSFLMX\MIXED`, `HMX_FLOW\MIXED`, `B_TEMP\<stage>`, `MOLEFRAC\MIXED\<COMP>`).
10. **Isolate First**: Test any unfamiliar block or kinetic formulation on a minimal 2-block flowsheet before embedding into a full plant.

## Confirmed Dead Ends (Hard-Blocked in `aspen-auto`)
1. `IHapp.RunScript` -> Confirmed no-op.
2. Bare headless `aspen.exe` -> Blocked on standard desktop licenses; use `Apwn.Document` COM.
3. `ASC` / `EO` COM object model (`EngineSimulation`, `ResolveBlock`) -> Dormant for standard Aspen Plus flowsheets.
4. `SC_METHOD` headless creation -> Leaves object `UNDERSPEC`.
5. Offline `.apw` binary editing -> Breaks proprietary serialization; always edit `.inp`/`.bkp`.
6. `IAPServerRte` parameters -> Return `UNKNOWN` for Aspen Plus.
7. `CASE-STUDY` -> Parsed silently, never executed; use multi-VARY `SENSITIVITY` grid instead.
8. Total mole balance on reactive / `RGibbs` blocks -> Moles are not conserved; use **element/atom** + **mass** balance.
9. LHHW text-level chemical substitution -> Rejected by parser; use verbatim template pruning + COM value edits.
10. `WILSON` for LLE / VLLE / 3-phase decanters -> Cannot predict liquid-liquid phase split; use `NRTL` or `UNIQUAC`.
11. Explicit `REBOILER=KETTLE` in RadFrac `.inp` -> Omit for kettle default, or use `REBOILER=NONE`.
12. Pitzer `GMPTPS` via `.inp` `BPVAL`/`PPVAL` -> Drops `CID2B` or fails parsing; write via COM `Elements.InsertRow(0, 0)`.
