"""Warm-session parametric sweeps and SciPy Differential Evolution optimization with JSONL checkpoint/resume."""
from __future__ import annotations

import csv
import json
from pathlib import Path
import time
from typing import Any, Callable

from .safe_expr import safe_eval_math_expr


def _load_completed_keys(checkpoint_path: Path) -> dict[str, dict[str, Any]]:
    done: dict[str, dict[str, Any]] = {}
    if not checkpoint_path.exists():
        return done
    for ln in checkpoint_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        st = ln.strip()
        if not st:
            continue
        try:
            rec = json.loads(st)
            if "point_key" in rec:
                done[str(rec["point_key"])] = rec
        except json.JSONDecodeError:
            continue
    return done


def _append_jsonl(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def warm_parametric_sweep(
    engine: Any,
    *,
    param_paths: list[str],
    grid_points: list[list[float]],
    read_paths: dict[str, str],
    checkpoint_jsonl: str | Path | None = None,
    csv_out: str | Path | None = None,
    reinit: bool = True,
    timeout_sec: float = 120.0,
    eval_fn: Callable[[list[float]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Execute a warm-session parametric sweep with JSONL checkpoint/resume & optional CSV export.

    Pass `eval_fn` only in offline tests; in production, operates directly on the active warm COM session.
    """
    ckpt_path = Path(checkpoint_jsonl).resolve() if checkpoint_jsonl else None
    completed = _load_completed_keys(ckpt_path) if ckpt_path else {}

    rows: list[dict[str, Any]] = []
    skipped_resumed = 0
    executed_new = 0
    t0 = time.perf_counter()

    for idx, pt in enumerate(grid_points):
        if len(pt) != len(param_paths):
            raise ValueError(f"Point #{idx} length {len(pt)} does not match param_paths length {len(param_paths)}.")
        pkey = json.dumps([round(float(x), 10) for x in pt])
        if pkey in completed:
            rows.append(completed[pkey])
            skipped_resumed += 1
            continue

        if eval_fn is not None:
            rec = eval_fn(pt)
            rec.setdefault("point_key", pkey)
            rec.setdefault("index", idx)
            rec.setdefault("inputs", dict(zip(param_paths, pt)))
        else:
            updates = [{"path": p, "value": float(v)} for p, v in zip(param_paths, pt)]
            engine.tree_set(updates)
            run_res = engine.run_session(reinit=reinit, timeout_sec=timeout_sec)
            read_res = engine.tree_get(list(read_paths.values()))["nodes"]
            outputs = {
                alias: (read_res.get(tpath) or {}).get("value")
                for alias, tpath in read_paths.items()
            }
            rec = {
                "index": idx,
                "point_key": pkey,
                "inputs": dict(zip(param_paths, pt)),
                "outputs": outputs,
                "classification": run_res["health"]["classification"],
                "PER_ERROR": run_res["health"]["PER_ERROR"],
                "elapsed_sec": run_res["elapsed_sec"],
            }

        if ckpt_path is not None:
            _append_jsonl(ckpt_path, rec)
        rows.append(rec)
        executed_new += 1

    if csv_out is not None and rows:
        out_p = Path(csv_out).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        in_cols = [f"in:{p}" for p in param_paths]
        out_cols = [f"out:{k}" for k in read_paths.keys()]
        fieldnames = ["index", "classification", "PER_ERROR", "elapsed_sec", *in_cols, *out_cols]
        with out_p.open("w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(fh, fieldnames=fieldnames)
            w.writeheader()
            for r in rows:
                flat = {
                    "index": r.get("index"),
                    "classification": r.get("classification"),
                    "PER_ERROR": r.get("PER_ERROR"),
                    "elapsed_sec": r.get("elapsed_sec"),
                }
                for p in param_paths:
                    flat[f"in:{p}"] = (r.get("inputs") or {}).get(p)
                for k in read_paths.keys():
                    flat[f"out:{k}"] = (r.get("outputs") or {}).get(k)
                w.writerow(flat)

    return {
        "total_points": len(grid_points),
        "executed_new": executed_new,
        "resumed_from_checkpoint": skipped_resumed,
        "elapsed_sec": round(time.perf_counter() - t0, 3),
        "checkpoint_jsonl": str(ckpt_path) if ckpt_path else None,
        "csv_out": str(Path(csv_out).resolve()) if csv_out else None,
        "rows": rows,
    }


def _safe_eval_objective(expr: str, outputs: dict[str, Any], x: list[float]) -> float:
    variables: dict[str, Any] = {"x": list(x)}
    for k, v in outputs.items():
        if v is not None:
            variables[k] = float(v)
    return safe_eval_math_expr(expr, variables)


def warm_optimize_de(
    engine: Any,
    *,
    param_paths: list[str],
    bounds: list[tuple[float, float]],
    read_paths: dict[str, str],
    objective_expr: str,
    direction: str = "minimize",
    maxiter: int = 8,
    popsize: int = 4,
    seed: int = 42,
    checkpoint_jsonl: str | Path | None = None,
    penalty: float = 1e12,
    eval_fn: Callable[[list[float]], tuple[dict[str, Any], bool]] | None = None,
) -> dict[str, Any]:
    """SciPy Differential Evolution optimizer over a warm Aspen session (upgrade of companion/04 & 05)."""
    from scipy.optimize import differential_evolution

    sign = 1.0 if direction.lower() == "minimize" else -1.0
    ckpt_path = Path(checkpoint_jsonl).resolve() if checkpoint_jsonl else None
    history: list[dict[str, Any]] = []
    best_record: dict[str, Any] | None = None

    def _obj(x_vec: Any) -> float:
        nonlocal best_record
        x_list = [float(v) for v in x_vec]
        if eval_fn is not None:
            outputs, ok = eval_fn(x_list)
        else:
            updates = [{"path": p, "value": v} for p, v in zip(param_paths, x_list)]
            engine.tree_set(updates)
            run_res = engine.run_session(reinit=True, timeout_sec=120.0)
            ok = run_res["health"]["classification"] in (
                "CONVERGED",
                "CONVERGED_WITH_INFO",
                "CONVERGED_WITH_WARNINGS",
            )
            nodes = engine.tree_get(list(read_paths.values()))["nodes"]
            outputs = {alias: (nodes.get(tp) or {}).get("value") for alias, tp in read_paths.items()}

        if not ok:
            score = penalty
            raw_obj = None
        else:
            try:
                raw_obj = _safe_eval_objective(objective_expr, outputs, x_list)
                score = sign * raw_obj
            except Exception:
                raw_obj = None
                score = penalty

        rec = {
            "eval_idx": len(history) + 1,
            "x": dict(zip(param_paths, [round(v, 6) for v in x_list])),
            "outputs": outputs,
            "ok": ok,
            "objective": raw_obj,
        }
        history.append(rec)
        if ckpt_path is not None:
            _append_jsonl(ckpt_path, rec)
        if ok and raw_obj is not None:
            if best_record is None or (sign * raw_obj < sign * best_record["objective"]):
                best_record = rec
        return score

    t0 = time.perf_counter()
    res = differential_evolution(
        _obj,
        bounds=bounds,
        maxiter=maxiter,
        popsize=popsize,
        seed=seed,
        polish=False,
        updating="immediate",
        workers=1,  # Strict serial execution for single-instance Aspen COM!
    )
    return {
        "success": bool(res.success),
        "direction": direction,
        "objective_expr": objective_expr,
        "evaluations": len(history),
        "elapsed_sec": round(time.perf_counter() - t0, 3),
        "best": best_record,
        "checkpoint_jsonl": str(ckpt_path) if ckpt_path else None,
    }
