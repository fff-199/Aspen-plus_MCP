"""Single-thread STA COM warm session manager with non-destructive process safety, snapshot/diff/rollback, and Mock COM support."""
from __future__ import annotations

import atexit
from concurrent.futures import Future
import difflib
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import threading
import time
from typing import Any, Callable
import uuid

from ..config import AspenAutoConfig, get_config, is_ascii_safe_path
from .lock import CrossProcessFileLock

ASPEN_PROCESS_NAMES = (
    "AspenPlus.exe",
    "apmain.exe",
    "CefSharp.BrowserSubprocess.exe",
    "AspenProperties.exe",
)

_TOP_KW_RE = re.compile(
    r"^(TITLE|DESCRIPTION|IN-UNITS|OUT-UNITS|DEF-STREAMS|DATABANKS|PROP-SOURCES|"
    r"COMPONENTS|CISOLID|NC-COMPS|FLOWSHEET|PROPERTIES|PROP-SET|PROP-DATA|PROP-TABLE|"
    r"PROP-REPLACE|ESTIMATE|HENRY-COMPS|CHEMISTRY|REACTIONS|STREAM|BLOCK|EO-CONV-OPTIONS|"
    r"EO-CONV-OPTI|DESIGN-SPEC|OPTIMIZATION|SENSITIVITY|CALCULATOR|CONVERGENCE|TEAR|"
    r"SEQUENCE|STREAM-REPOR|REPORT|HISTORY|RUN-CONTROL|SIM-OPTIONS|SYS-OPTIONS|DYNAMICS|"
    r"DISABLE|END|;)\b",
    re.I,
)


def list_running_aspen_gui_pids() -> list[int]:
    """Return PIDs of currently running AspenPlus.exe processes on Windows (empty on non-Windows)."""
    if os.name != "nt":
        return []
    try:
        proc = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq AspenPlus.exe", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            check=False,
        )
        pids: list[int] = []
        for ln in proc.stdout.splitlines():
            if "AspenPlus.exe" in ln:
                parts = [p.strip().strip('"') for p in ln.split(",")]
                if len(parts) >= 2 and parts[1].isdigit():
                    pids.append(int(parts[1]))
        return pids
    except Exception:
        return []


def kill_aspen_processes(wait_sec: float = 8.0) -> None:
    """Terminate Aspen Plus / engine / CefSharp zombie processes on Windows and wait for COM cleanup."""
    if os.name != "nt":
        return
    for proc in ASPEN_PROCESS_NAMES:
        subprocess.run(["taskkill", "/F", "/IM", proc], capture_output=True, check=False)
    if wait_sec > 0:
        time.sleep(wait_sec)


def strip_pure_prop_tables(inp_text: str) -> tuple[str, int]:
    """Remove Export(4)-emitted `PROP-TABLE PURE-*` / `PROP-TABLE GENERIC` sections that silently block Run2()."""
    lines = inp_text.splitlines()
    out: list[str] = []
    skipping = False
    removed = 0
    for ln in lines:
        stripped = ln.strip()
        is_top = bool(ln) and not ln[0].isspace() and bool(_TOP_KW_RE.match(stripped))
        if is_top:
            if re.match(r"^PROP-TABLE\s+(PURE-[A-Z0-9_-]*|GENERIC)\b", stripped, re.I):
                skipping = True
                removed += 1
                continue
            else:
                skipping = False
        if not skipping:
            out.append(ln)
    return "\n".join(out) + ("\n" if inp_text.endswith("\n") else ""), removed


def _classify_health(health: dict[str, Any]) -> str:
    per = health.get("PER_ERROR")
    uos = health.get("UOSSTAT2")
    bstats = health.get("block_stats", {}) or {}
    nonzero_blocks = [b for b, st in bstats.items() if st not in (None, 0)]
    if per == 0 and not nonzero_blocks:
        return "CONVERGED"
    if per == 1 and uos == 8 and not nonzero_blocks:
        return "CONVERGED_WITH_INFO"
    if per == 1 and not nonzero_blocks:
        return "CONVERGED_WITH_WARNINGS"
    return "FAILED"


def _safe_node_value(tree: Any, path: str, default: Any = None) -> Any:
    try:
        nd = tree.FindNode(path)
        return nd.Value if nd is not None else default
    except Exception:
        return default


class AspenRuntimeManager:
    """Stateful single-instance STA COM manager with non-destructive process safety & snapshot/rollback.

    Pass `com_factory` (returning a FakeApwnDocument) to run full runtime/MCP/workflow tests on
    Linux/macOS/Windows CI without Aspen Plus installed.
    """

    def __init__(
        self,
        config: AspenAutoConfig | None = None,
        *,
        com_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.config = config or get_config()
        self._com_factory = com_factory
        self._lock = CrossProcessFileLock(self.config.lock_file, timeout_sec=60.0)
        self._queue: queue.Queue[tuple[Callable[..., Any], tuple[Any, ...], dict[str, Any], Future[Any]] | None] = (
            queue.Queue()
        )
        self._worker_thread: threading.Thread | None = None
        self._worker_lock = threading.Lock()

        # Session state (mutated only on STA worker thread)
        self._app: Any = None
        self._source_file: Path | None = None
        self._stage_dir: Path | None = None
        self._staged_file: Path | None = None
        self._opened_at: float | None = None
        self._run_count: int = 0
        self._last_health: dict[str, Any] | None = None
        self._last_run_sec: float | None = None
        self._stripped_prop_tables: int = 0
        self._snapshots: dict[str, dict[str, Any]] = {}
        self._owned_session: bool = False
        self._orphaned_after_timeout: bool = False
        self._timeout_surviving_pids: list[int] = []

        atexit.register(self._atexit_cleanup)

    def _ensure_worker(self) -> None:
        with self._worker_lock:
            if self._worker_thread is not None and self._worker_thread.is_alive():
                return
            t = threading.Thread(target=self._sta_loop, name="aspen-sta-com", daemon=True)
            t.start()
            self._worker_thread = t

    def _sta_loop(self) -> None:
        pythoncom = None
        if self._com_factory is None and os.name == "nt":
            try:
                import pythoncom as _pc

                pythoncom = _pc
                pythoncom.CoInitialize()
            except Exception:
                pythoncom = None

        try:
            while True:
                item = self._queue.get()
                if item is None:
                    break
                fn, args, kwargs, fut = item
                if fut.set_running_or_notify_cancel():
                    try:
                        res = fn(*args, **kwargs)
                        fut.set_result(res)
                    except Exception as exc:
                        fut.set_exception(exc)
        finally:
            try:
                self._close_on_sta(post_kill_wait=0.0)
            except Exception:
                pass
            if pythoncom is not None:
                try:
                    pythoncom.CoUninitialize()
                except Exception:
                    pass

    def _call_sta(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        self._ensure_worker()
        fut: Future[Any] = Future()
        self._queue.put((fn, args, kwargs, fut))
        return fut.result()

    def _atexit_cleanup(self) -> None:
        try:
            if self._app is not None or self._lock.acquired:
                self.close_session(post_kill_wait=0.5)
        except Exception:
            pass

    def _dispatch_com(self) -> Any:
        if self._com_factory is not None:
            return self._com_factory()
        if os.name != "nt":
            raise RuntimeError("Real Aspen Plus COM automation requires Windows with Aspen Plus installed.")
        import win32com.client

        return win32com.client.Dispatch("Apwn.Document")

    # ------------------------------------------------------------------
    # Session Lifecycle
    # ------------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        return self._call_sta(self._status_on_sta)

    def _status_on_sta(self) -> dict[str, Any]:
        return {
            "is_open": self._app is not None,
            "is_mock": self._com_factory is not None,
            "source_file": str(self._source_file) if self._source_file else None,
            "stage_dir": str(self._stage_dir) if self._stage_dir else None,
            "staged_file": str(self._staged_file) if self._staged_file else None,
            "opened_at": self._opened_at,
            "run_count": self._run_count,
            "last_run_sec": self._last_run_sec,
            "orphaned_after_timeout": self._orphaned_after_timeout,
            "timeout_surviving_pids": list(self._timeout_surviving_pids),
            "last_health": self._last_health,
            "stripped_prop_tables": self._stripped_prop_tables,
            "snapshots": sorted(self._snapshots.keys()),
            "lock_acquired": self._lock.acquired,
            "lock_holder": self._lock.read_holder_info(),
        }

    def open_session(
        self,
        source_file: str | Path,
        *,
        visible: bool = True,
        pre_kill_wait: float = 8.0,
        max_init_retries: int = 2,
        strip_prop_tables: bool = True,
        com_patches: list[dict[str, Any]] | None = None,
        force_kill_existing: bool | None = None,
    ) -> dict[str, Any]:
        return self._call_sta(
            self._open_on_sta,
            Path(source_file),
            visible=visible,
            pre_kill_wait=pre_kill_wait,
            max_init_retries=max_init_retries,
            strip_prop_tables=strip_prop_tables,
            com_patches=com_patches,
            force_kill_existing=force_kill_existing,
        )

    def _open_on_sta(
        self,
        source_file: Path,
        *,
        visible: bool,
        pre_kill_wait: float,
        max_init_retries: int,
        strip_prop_tables: bool,
        com_patches: list[dict[str, Any]] | None,
        force_kill_existing: bool | None,
    ) -> dict[str, Any]:
        src = source_file.resolve()
        if not src.exists():
            raise FileNotFoundError(f"Aspen model file not found: {src}")
        ext = src.suffix.lower()
        if ext not in (".inp", ".bkp", ".apw"):
            raise ValueError(f"Unsupported Aspen file extension '{ext}'. Expected .inp, .bkp, or .apw.")

        if self._app is not None:
            self._close_on_sta(post_kill_wait=1.0 if self._com_factory is None else 0.0)

        # Non-destructive process guard: protect external user GUI windows unless explicitly authorized
        allow_kill = self.config.allow_global_kill if force_kill_existing is None else bool(force_kill_existing)
        if self._com_factory is None:
            existing_pids = list_running_aspen_gui_pids()
            if existing_pids and not allow_kill:
                raise RuntimeError(
                    f"Detected running AspenPlus.exe process(es) {existing_pids}. "
                    "To protect unsaved GUI models, aspen-auto will not force-kill existing Aspen windows by default. "
                    "Close Aspen Plus manually, or pass force_kill_existing=True / set ASPEN_ALLOW_GLOBAL_KILL=1."
                )

        stage_root = self.config.ensure_safe_stage_root()
        stage_dir = stage_root / f"sess_{uuid.uuid4().hex[:10]}"
        stage_dir.mkdir(parents=True, exist_ok=True)
        if not is_ascii_safe_path(stage_dir):
            raise ValueError(f"Stage dir is not ASCII-safe: {stage_dir}")

        staged_file = stage_dir / f"model{ext}"
        stripped_cnt = 0
        if ext == ".inp" and strip_prop_tables:
            raw = src.read_text(encoding="utf-8", errors="ignore")
            cleaned, stripped_cnt = strip_pure_prop_tables(raw)
            staged_file.write_text(cleaned, encoding="utf-8")
        else:
            shutil.copy2(src, staged_file)

        self._lock.acquire(owner=f"open:{src.name}")

        last_exc: Exception | None = None
        t0 = time.perf_counter()
        for attempt in range(max_init_retries + 1):
            if self._com_factory is None and allow_kill:
                kill_aspen_processes(pre_kill_wait if attempt == 0 else 9.0)
            try:
                app = self._dispatch_com()
                app.InitFromFile2(str(staged_file))
                app.SuppressDialogs = True
                app.Visible = visible
                self._app = app
                self._owned_session = True
                self._source_file = src
                self._stage_dir = stage_dir
                self._staged_file = staged_file
                self._opened_at = time.time()
                self._run_count = 0
                self._last_health = None
                self._last_run_sec = None
                self._stripped_prop_tables = stripped_cnt
                self._snapshots = {}
                patch_results = self._apply_patches_on_sta(com_patches) if com_patches else []
                return {
                    "opened": True,
                    "source_file": str(src),
                    "staged_file": str(staged_file),
                    "elapsed_sec": round(time.perf_counter() - t0, 3),
                    "stripped_prop_tables": stripped_cnt,
                    "com_patches_applied": patch_results,
                }
            except Exception as exc:
                last_exc = exc
                if "-2147417851" not in str(exc) and attempt >= max_init_retries:
                    break

        self._lock.release()
        shutil.rmtree(stage_dir, ignore_errors=True)
        raise RuntimeError(f"InitFromFile2 failed for {src} (staged at {staged_file}): {last_exc}") from last_exc

    def close_session(self, post_kill_wait: float = 2.0) -> dict[str, Any]:
        return self._call_sta(self._close_on_sta, post_kill_wait=post_kill_wait)

    def _close_on_sta(self, post_kill_wait: float = 2.0) -> dict[str, Any]:
        was_open = self._app is not None
        if self._app is not None:
            try:
                self._app.Quit()
            except Exception:
                try:
                    self._app.Close()
                except Exception:
                    pass
            self._app = None
        # Only run global taskkill if explicitly allowed via config; otherwise rely on clean Quit()
        if was_open and self._com_factory is None and self.config.allow_global_kill and post_kill_wait > 0:
            kill_aspen_processes(post_kill_wait)
        if self._stage_dir is not None:
            shutil.rmtree(self._stage_dir, ignore_errors=True)
            self._stage_dir = None
        self._staged_file = None
        self._source_file = None
        self._opened_at = None
        self._owned_session = False
        self._snapshots = {}
        self._lock.release()
        return {"closed": True, "was_open": was_open}

    def _require_open(self) -> Any:
        if self._app is None:
            raise RuntimeError("No active Aspen COM session. Call open_session() first.")
        return self._app

    # ------------------------------------------------------------------
    # Snapshot / Diff / Rollback (Safe Experimentation)
    # ------------------------------------------------------------------
    def snapshot_session(self, name: str, *, note: str = "") -> dict[str, Any]:
        return self._call_sta(self._snapshot_on_sta, name, note=note)

    def _snapshot_on_sta(self, name: str, *, note: str) -> dict[str, Any]:
        self._require_open()
        assert self._stage_dir is not None
        safe_name = re.sub(r"[^A-Za-z0-9_-]", "_", name.strip())
        if not safe_name:
            raise ValueError("Snapshot name cannot be empty.")
        snap_dir = self._stage_dir / "snapshots"
        snap_dir.mkdir(parents=True, exist_ok=True)
        snap_inp = snap_dir / f"{safe_name}.inp"
        self._export_on_sta(
            4,
            snap_inp,
            timeout_sec=30.0,
            stable_polls=1 if self._com_factory else 3,
            poll_sec=0.05 if self._com_factory else 0.3,
            strip_pure_prop_table=True,
            bypass_workdir_check=True,
        )
        rec = {
            "name": safe_name,
            "path": str(snap_inp),
            "created_at": time.time(),
            "note": note,
            "size_bytes": snap_inp.stat().st_size,
        }
        self._snapshots[safe_name] = rec
        return {"snapshotted": True, **rec}

    def diff_snapshots(self, snapshot_a: str, snapshot_b: str | None = None, *, max_lines: int = 120) -> dict[str, Any]:
        return self._call_sta(self._diff_on_sta, snapshot_a, snapshot_b, max_lines=max_lines)

    def _diff_on_sta(self, snapshot_a: str, snapshot_b: str | None, *, max_lines: int) -> dict[str, Any]:
        if snapshot_a not in self._snapshots:
            raise KeyError(f"Snapshot '{snapshot_a}' not found. Available: {sorted(self._snapshots.keys())}")
        txt_a = Path(self._snapshots[snapshot_a]["path"]).read_text(encoding="utf-8", errors="ignore").splitlines()
        if snapshot_b is not None:
            if snapshot_b not in self._snapshots:
                raise KeyError(f"Snapshot '{snapshot_b}' not found. Available: {sorted(self._snapshots.keys())}")
            txt_b = Path(self._snapshots[snapshot_b]["path"]).read_text(encoding="utf-8", errors="ignore").splitlines()
            label_b = snapshot_b
        else:
            assert self._stage_dir is not None
            cur_p = self._stage_dir / "snapshots" / "_current_diff_tmp.inp"
            cur_p.parent.mkdir(parents=True, exist_ok=True)
            self._export_on_sta(
                4,
                cur_p,
                timeout_sec=30.0,
                stable_polls=1 if self._com_factory else 3,
                poll_sec=0.05 if self._com_factory else 0.3,
                strip_pure_prop_table=True,
                bypass_workdir_check=True,
            )
            txt_b = cur_p.read_text(encoding="utf-8", errors="ignore").splitlines()
            label_b = "CURRENT"

        diff_lines = list(difflib.unified_diff(txt_a, txt_b, fromfile=snapshot_a, tofile=label_b, lineterm=""))
        return {
            "from": snapshot_a,
            "to": label_b,
            "identical": len(diff_lines) == 0,
            "diff_line_count": len(diff_lines),
            "truncated": len(diff_lines) > max_lines,
            "diff": "\n".join(diff_lines[:max_lines]),
        }

    def rollback_snapshot(self, name: str, *, visible: bool = True) -> dict[str, Any]:
        return self._call_sta(self._rollback_on_sta, name, visible=visible)

    def _rollback_on_sta(self, name: str, *, visible: bool) -> dict[str, Any]:
        if name not in self._snapshots:
            raise KeyError(f"Snapshot '{name}' not found. Available: {sorted(self._snapshots.keys())}")
        snap_src = Path(self._snapshots[name]["path"])
        # Copy snapshot outside stage_dir before reopening so close_session cleanup doesn't delete it
        stage_root = self.config.ensure_safe_stage_root()
        restore_copy = stage_root / f"restore_{name}_{uuid.uuid4().hex[:6]}.inp"
        shutil.copy2(snap_src, restore_copy)
        saved_meta = dict(self._snapshots)
        try:
            res = self._open_on_sta(
                restore_copy,
                visible=visible,
                pre_kill_wait=2.0,
                max_init_retries=1,
                strip_prop_tables=True,
                com_patches=None,
                force_kill_existing=self.config.allow_global_kill,
            )
            res["rolled_back_to"] = name
            res["previous_snapshots_cleared"] = sorted(saved_meta.keys())
            return res
        finally:
            try:
                restore_copy.unlink(missing_ok=True)
            except OSError:
                pass

    # ------------------------------------------------------------------
    # Tree Inspection, Mutation & Declarative COM Patches
    # ------------------------------------------------------------------
    def tree_get(
        self,
        paths: list[str],
        *,
        include_children: bool = False,
        max_children: int = 50,
    ) -> dict[str, Any]:
        return self._call_sta(self._tree_get_on_sta, paths, include_children=include_children, max_children=max_children)

    def _tree_get_on_sta(self, paths: list[str], *, include_children: bool, max_children: int) -> dict[str, Any]:
        app = self._require_open()
        tree = app.Tree
        out: dict[str, Any] = {}
        for p in paths:
            try:
                nd = tree.FindNode(p)
                if nd is None:
                    out[p] = {"found": False}
                    continue
                rec: dict[str, Any] = {"found": True, "name": getattr(nd, "Name", None), "value": getattr(nd, "Value", None)}
                try:
                    u = nd.UnitString
                    if u:
                        rec["unit"] = u
                except Exception:
                    pass
                if include_children:
                    try:
                        els = nd.Elements
                        cnt = els.Count
                        rec["child_count"] = cnt
                        rec["children"] = [els.Item(i).Name for i in range(min(cnt, max_children))]
                    except Exception:
                        pass
                out[p] = rec
            except Exception as exc:
                out[p] = {"found": False, "error": str(exc)}
        return {"count": len(out), "nodes": out}

    def tree_set(self, updates: list[dict[str, Any]]) -> dict[str, Any]:
        return self._call_sta(self._tree_set_on_sta, updates)

    def _tree_set_on_sta(self, updates: list[dict[str, Any]]) -> dict[str, Any]:
        app = self._require_open()
        tree = app.Tree
        results: list[dict[str, Any]] = []
        for u in updates:
            p = u["path"]
            val = u["value"]
            unit = u.get("unit")
            nd = tree.FindNode(p)
            if nd is None:
                results.append({"path": p, "ok": False, "error": "Node not found"})
                continue
            try:
                unit_applied = True
                unit_warning: str | None = None
                if unit:
                    try:
                        nd.SetValueUnitAndBasis(val, unit, None)
                    except Exception as u_exc:
                        unit_applied = False
                        unit_warning = f"SetValueUnitAndBasis({unit!r}) failed ({u_exc}); fell back to raw Value."
                        nd.Value = val
                else:
                    nd.Value = val
                rb = getattr(nd, "Value", None)
                rb_u = None
                try:
                    rb_u = nd.UnitString
                except Exception:
                    pass
                entry: dict[str, Any] = {"path": p, "ok": True, "written": val, "readback": rb, "unit": rb_u}
                if unit:
                    entry["unit_applied"] = unit_applied
                    if unit_warning:
                        entry["unit_warning"] = unit_warning
                results.append(entry)
            except Exception as exc:
                results.append({"path": p, "ok": False, "written": val, "error": str(exc)})
        return {"count": len(results), "all_ok": all(r["ok"] for r in results), "results": results}

    def apply_com_patches(self, patches: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return self._call_sta(self._apply_patches_on_sta, patches)

    def _apply_patches_on_sta(self, patches: list[dict[str, Any]]) -> list[dict[str, Any]]:
        app = self._require_open()
        tree = app.Tree
        results: list[dict[str, Any]] = []
        for patch in patches:
            kind = str(patch.get("kind", "set")).lower()
            if kind == "set":
                results.append({"kind": kind, **self._tree_set_on_sta([patch])["results"][0]})
            elif kind == "rcstr_phase":
                blk = patch["block"]
                res = self._tree_set_on_sta([{"path": rf"\Data\Blocks\{blk}\Input\PHASE", "value": patch.get("phase", "L")}])["results"][0]
                results.append({"kind": kind, "block": blk, **res})
            elif kind == "reaction_cbasis":
                rset, rno = patch["reaction_set"], patch.get("rxn_no", 1)
                basis = str(patch.get("basis", "MASSFRAC")).replace("-", "")
                res = self._tree_set_on_sta([{"path": rf"\Data\Reactions\Reactions\{rset}\Input\R_D_CBASIS\{rno}", "value": basis}])["results"][0]
                results.append({"kind": kind, "reaction_set": rset, **res})
            elif kind == "kop":
                opset, slot, val = patch["opset"], int(patch["slot"]), int(patch["value"])
                res = self._tree_set_on_sta([{"path": rf"\Data\Properties\Property Methods\{opset}\Input\OPCODE\#{slot}", "value": val}])["results"][0]
                results.append({"kind": kind, "opset": opset, "slot": slot, **res})
            elif kind == "pitzer_gmptps":
                base = r"\Data\Properties\Parameters\Electrolyte Pair\GMPTPS-1\Input"
                cid1a, cid2a, cid2b, val = patch["cid1a"], patch["cid2a"], patch["cid2b"], float(patch["value"])
                try:
                    for col, v in (("CID1A", cid1a), ("CID2A", cid2a), ("CID2B", cid2b), ("UVALUE", val)):
                        tbl = tree.FindNode(rf"{base}\{col}\GMPTPS")
                        if tbl is None:
                            raise RuntimeError(f"GMPTPS table node missing: {base}\\{col}\\GMPTPS")
                        if col == "CID1A":
                            tbl.Elements.InsertRow(0, 0)
                        tbl.Elements.Item(0).Value = v
                    results.append({"kind": kind, "ok": True, "ions": [cid1a, cid2a, cid2b], "value": val})
                except Exception as exc:
                    results.append({"kind": kind, "ok": False, "error": str(exc)})
            else:
                results.append({"kind": kind, "ok": False, "error": f"Unknown COM patch kind: {kind}"})
        return results

    # ------------------------------------------------------------------
    # Simulation Execution & Health
    # ------------------------------------------------------------------
    def run_simulation(self, *, reinit: bool = False, timeout_sec: float = 180.0, poll_sec: float = 0.25) -> dict[str, Any]:
        return self._call_sta(self._run_on_sta, reinit=reinit, timeout_sec=timeout_sec, poll_sec=poll_sec)

    def _run_on_sta(self, *, reinit: bool, timeout_sec: float, poll_sec: float) -> dict[str, Any]:
        app = self._require_open()
        if reinit:
            try:
                app.Reinit()
            except Exception:
                pass

        timed_out = threading.Event()
        done = threading.Event()

        def _watchdog() -> None:
            if not done.wait(timeout=timeout_sec):
                timed_out.set()
                if self._com_factory is None and self.config.allow_global_kill:
                    kill_aspen_processes(wait_sec=1.0)

        wd = threading.Thread(target=_watchdog, name="aspen-run-watchdog", daemon=True)
        wd.start()

        def _handle_timeout(orig_exc: Exception | None = None) -> None:
            # Try graceful Engine.Stop() / Close() before detaching COM handle so we minimize orphaned processes.
            try:
                stop_fn = getattr(getattr(app, "Engine", None), "Stop", None)
                if callable(stop_fn):
                    stop_fn()
            except Exception:
                pass
            if self._com_factory is None and self.config.allow_global_kill:
                kill_aspen_processes(wait_sec=1.0)
            else:
                try:
                    if not getattr(getattr(app, "Engine", None), "IsRunning", False):
                        app.Close()
                except Exception:
                    pass
            surviving = list_running_aspen_gui_pids() if self._com_factory is None else []
            self._orphaned_after_timeout = bool(surviving)
            self._timeout_surviving_pids = surviving
            self._app = None
            self._owned_session = False
            self._lock.release()
            pid_note = (
                f" Surviving AspenPlus.exe PIDs: {surviving} (set ASPEN_ALLOW_GLOBAL_KILL=1 or close manually)."
                if surviving
                else ""
            )
            msg = f"Aspen Run2() exceeded watchdog timeout ({timeout_sec}s).{pid_note}"
            if orig_exc is not None:
                raise TimeoutError(msg) from orig_exc
            raise TimeoutError(msg)

        t0 = time.perf_counter()
        try:
            app.Run2()
            try:
                while getattr(app.Engine, "IsRunning", False):
                    if timed_out.is_set():
                        break
                    time.sleep(poll_sec)
            except Exception:
                pass
        except Exception as exc:
            done.set()
            if timed_out.is_set():
                _handle_timeout(exc)
            raise
        finally:
            done.set()

        if timed_out.is_set():
            _handle_timeout()

        elapsed = round(time.perf_counter() - t0, 3)
        self._run_count += 1
        self._last_run_sec = elapsed
        health = self._read_health_on_sta()
        self._last_health = health
        return {"run_index": self._run_count, "reinit": reinit, "elapsed_sec": elapsed, "health": health}

    def read_run_health(self) -> dict[str, Any]:
        return self._call_sta(self._read_health_on_sta)

    def _read_health_on_sta(self) -> dict[str, Any]:
        app = self._require_open()
        tree = app.Tree
        per_error = _safe_node_value(tree, r"\Data\Results Summary\Run-Status\Output\PER_ERROR")
        uosstat2 = _safe_node_value(tree, r"\Data\Results Summary\Run-Status\Output\UOSSTAT2")

        block_stats: dict[str, Any] = {}
        block_msgs: dict[str, str] = {}
        blks_node = tree.FindNode(r"\Data\Blocks")
        if blks_node is not None:
            try:
                els = blks_node.Elements
                for i in range(els.Count):
                    bname = els.Item(i).Name
                    st = _safe_node_value(tree, rf"\Data\Blocks\{bname}\Output\BLKSTAT")
                    block_stats[bname] = int(st) if st is not None else None
                    if st not in (None, 0):
                        msg = _safe_node_value(tree, rf"\Data\Blocks\{bname}\Output\BLKMSG\1")
                        if msg:
                            block_msgs[bname] = str(msg)
            except Exception:
                pass

        health: dict[str, Any] = {
            "PER_ERROR": int(per_error) if per_error is not None else None,
            "UOSSTAT2": int(uosstat2) if uosstat2 is not None else None,
            "block_stats": block_stats,
            "block_messages": block_msgs,
        }
        health["classification"] = _classify_health(health)
        return health

    # ------------------------------------------------------------------
    # Safe Transparent Export & SaveAs (Pure-ASCII Stage -> Validated User Path)
    # ------------------------------------------------------------------
    def export_file(
        self,
        export_type: int,
        dest_path: str | Path,
        *,
        timeout_sec: float = 45.0,
        stable_polls: int = 3,
        poll_sec: float = 0.3,
        strip_pure_prop_table: bool = False,
    ) -> dict[str, Any]:
        return self._call_sta(
            self._export_on_sta,
            export_type,
            Path(dest_path),
            timeout_sec=timeout_sec,
            stable_polls=1 if self._com_factory else stable_polls,
            poll_sec=0.02 if self._com_factory else poll_sec,
            strip_pure_prop_table=strip_pure_prop_table,
            bypass_workdir_check=False,
        )

    def _export_on_sta(
        self,
        export_type: int,
        dest_path: Path,
        *,
        timeout_sec: float,
        stable_polls: int,
        poll_sec: float,
        strip_pure_prop_table: bool,
        bypass_workdir_check: bool,
    ) -> dict[str, Any]:
        app = self._require_open()
        assert self._stage_dir is not None
        dest = dest_path.resolve() if bypass_workdir_check else self.config.validate_write_path(dest_path)

        ext = {2: ".rep", 4: ".inp"}.get(export_type, ".out")
        stage_out = self._stage_dir / f"export_{export_type}_{uuid.uuid4().hex[:8]}{ext}"
        app.Export(export_type, str(stage_out))

        deadline = time.perf_counter() + timeout_sec
        last_size = -1
        stable_cnt = 0
        while time.perf_counter() < deadline:
            if stage_out.exists():
                sz = stage_out.stat().st_size
                if sz > 0 and sz == last_size:
                    stable_cnt += 1
                    if stable_cnt >= stable_polls:
                        break
                else:
                    stable_cnt = 0
                    last_size = sz
            time.sleep(poll_sec)

        if not stage_out.exists() or stage_out.stat().st_size == 0:
            raise TimeoutError(f"Aspen Export({export_type}) produced empty/missing output at {stage_out}")

        dest.parent.mkdir(parents=True, exist_ok=True)
        stripped = 0
        if export_type == 4 and strip_pure_prop_table:
            txt = stage_out.read_text(encoding="utf-8", errors="ignore")
            cleaned, stripped = strip_pure_prop_tables(txt)
            dest.write_text(cleaned, encoding="utf-8")
        else:
            shutil.copy2(stage_out, dest)

        return {
            "exported": True,
            "export_type": export_type,
            "dest_path": str(dest),
            "size_bytes": dest.stat().st_size,
            "stripped_prop_tables": stripped,
        }

    def save_as(self, dest_bkp: str | Path) -> dict[str, Any]:
        return self._call_sta(self._save_as_on_sta, Path(dest_bkp))

    def _save_as_on_sta(self, dest_bkp: Path) -> dict[str, Any]:
        app = self._require_open()
        assert self._stage_dir is not None
        dest = self.config.validate_write_path(dest_bkp)
        stage_bkp = self._stage_dir / f"saved_{uuid.uuid4().hex[:8]}.bkp"
        app.SaveAs(str(stage_bkp))
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(stage_bkp, dest)
        return {"saved": True, "dest_path": str(dest), "size_bytes": dest.stat().st_size}

    def execute_on_sta(self, fn: Callable[[Any], Any]) -> Any:
        def _runner() -> Any:
            return fn(self._require_open())

        return self._call_sta(_runner)
