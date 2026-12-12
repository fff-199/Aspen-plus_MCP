"""One-call panoramic Model Dossier for rapidly understanding unfamiliar complex .bkp / .inp flowsheets."""
from __future__ import annotations

from typing import Any

from ..runtime.worker import AspenRuntimeManager
from .extractors import _child_names, _extract_topology_from_tree, _read_scalar


def _detect_recycle_cycles(block_ports: dict[str, dict[str, list[str]]]) -> list[list[str]]:
    """Detect directed recycle loops across flowsheet blocks using DFS."""
    stream_to_dests: dict[str, list[str]] = {}
    for b, ports in block_ports.items():
        for s in ports.get("inlets", []):
            stream_to_dests.setdefault(s, []).append(b)

    adj: dict[str, list[str]] = {}
    for b, ports in block_ports.items():
        nbrs: list[str] = []
        for s in ports.get("outlets", []):
            nbrs.extend(stream_to_dests.get(s, []))
        adj[b] = sorted(set(nbrs))

    cycles: list[list[str]] = []
    seen_sigs: set[tuple[str, ...]] = set()

    def _dfs(node: str, path: list[str], on_stack: set[str]) -> None:
        for nxt in adj.get(node, []):
            if nxt in on_stack:
                idx = path.index(nxt)
                cyc = path[idx:] + [nxt]
                sig = tuple(sorted(cyc[:-1]))
                if sig not in seen_sigs:
                    seen_sigs.add(sig)
                    cycles.append(cyc)
            elif len(path) < 30:
                on_stack.add(nxt)
                path.append(nxt)
                _dfs(nxt, path, on_stack)
                path.pop()
                on_stack.remove(nxt)

    for start in sorted(adj.keys()):
        _dfs(start, [start], {start})
    return cycles


def extract_model_dossier(runtime: AspenRuntimeManager) -> dict[str, Any]:
    """Produce a compact panoramic summary of the active Aspen Plus model in one STA call."""

    def _work(app: Any) -> dict[str, Any]:
        tree = app.Tree

        # 1. Components
        comp_root = tree.FindNode(r"\Data\Components\Specifications\Input\DBNAME")
        comp_ids = _child_names(comp_root)
        components: list[dict[str, Any]] = []
        for cid in comp_ids:
            dbname, _ = _read_scalar(tree, rf"\Data\Components\Specifications\Input\DBNAME\{cid}")
            aname, _ = _read_scalar(tree, rf"\Data\Components\Specifications\Input\ANAME\{cid}")
            components.append({"id": cid, "databank_name": dbname, "alias": aname})

        # 2. Property Method & Paradigm
        opset, _ = _read_scalar(tree, r"\Data\Properties\Specifications\Input\GOPSETNAME")
        if not opset:
            opset, _ = _read_scalar(tree, r"\Data\Properties\Global\Input\OPSETNAME")
        paradigm, _ = _read_scalar(tree, r"\Data\Setup\Sim-Options\Input\PARADIGM")

        # 3. Topology & Recycle Loop Detection
        topo = _extract_topology_from_tree(tree)
        cycles = _detect_recycle_cycles(topo.get("block_ports", {}))

        # 4. Block Inventory
        blocks_summary: list[dict[str, Any]] = []
        for b in topo.get("blocks", []):
            bn = tree.FindNode(rf"\Data\Blocks\{b}")
            btype: Any = None
            if bn is not None:
                try:
                    btype = bn.AttributeValue(6)
                except Exception:
                    btype = None
                if not btype:
                    btype = getattr(bn, "Value", None)
            bstat, _ = _read_scalar(tree, rf"\Data\Blocks\{b}\Output\BLKSTAT")
            qcalc, q_u = _read_scalar(tree, rf"\Data\Blocks\{b}\Output\QCALC")
            cond_q, _ = _read_scalar(tree, rf"\Data\Blocks\{b}\Output\COND_DUTY")
            reb_q, _ = _read_scalar(tree, rf"\Data\Blocks\{b}\Output\REB_DUTY")
            ports = topo.get("block_ports", {}).get(b, {})
            blocks_summary.append(
                {
                    "id": b,
                    "type": str(btype) if btype else "UNKNOWN",
                    "blkstat": bstat,
                    "inlets": ports.get("inlets", []),
                    "outlets": ports.get("outlets", []),
                    "qcalc": qcalc,
                    "qcalc_unit": q_u,
                    "cond_duty": cond_q,
                    "reb_duty": reb_q,
                }
            )

        # 5. Reactions & Analysis Tools Inventory
        rxn_sets = _child_names(tree.FindNode(r"\Data\Reactions\Reactions"))
        chem_ids = _child_names(tree.FindNode(r"\Data\Reactions\Chemistry"))
        sens_ids = _child_names(tree.FindNode(r"\Data\Model Analysis Tools\Sensitivity"))
        opt_ids = _child_names(tree.FindNode(r"\Data\Model Analysis Tools\Optimization"))
        ds_ids = _child_names(tree.FindNode(r"\Data\Flowsheeting Options\Design-Spec"))
        calc_ids = _child_names(tree.FindNode(r"\Data\Flowsheeting Options\Calculator"))
        conv_ids = _child_names(tree.FindNode(r"\Data\Convergence\Convergence"))

        return {
            "property_method": str(opset) if opset else None,
            "paradigm": str(paradigm) if paradigm else "SM",
            "component_count": len(components),
            "components": components,
            "stream_count": len(topo.get("streams", [])),
            "boundary_feeds": topo.get("boundary_feeds", []),
            "boundary_products": topo.get("boundary_products", []),
            "internal_streams": topo.get("internal_streams", []),
            "recycle_loops": cycles,
            "has_recycle_loops": len(cycles) > 0,
            "block_count": len(blocks_summary),
            "blocks": blocks_summary,
            "reactions": rxn_sets,
            "chemistry": chem_ids,
            "analysis_tools": {
                "sensitivity": sens_ids,
                "optimization": opt_ids,
                "design_spec": ds_ids,
                "calculator": calc_ids,
                "convergence": conv_ids,
            },
        }

    dossier = runtime.execute_on_sta(_work)
    dossier["run_health"] = runtime.read_run_health()
    return dossier
