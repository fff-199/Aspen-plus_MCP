"""Universal Aspen Plus COM tree extractors (streams, blocks, topology, sensitivity)."""
from __future__ import annotations

from typing import Any

from ..runtime.worker import AspenRuntimeManager


def _read_scalar(tree: Any, path: str, *, allow_table: bool = False) -> tuple[Any, str | None]:
    """Read a scalar leaf node. Returns (None, None) for table nodes unless allow_table=True."""
    try:
        nd = tree.FindNode(path)
        if nd is None:
            return None, None
        if not allow_table:
            try:
                if nd.Elements.Count > 0:
                    return None, None
            except Exception:
                pass
        val = nd.Value
        unit = None
        try:
            u = nd.UnitString
            if u:
                unit = str(u)
        except Exception:
            pass
        return val, unit
    except Exception:
        return None, None


def _read_stream_metric(tree: Any, path: str, *, extensive: bool = False) -> tuple[Any, str | None]:
    """Read stream scalar OR substream-indexed table (e.g. MASSFLMX\\MIXED, HMX_FLOW\\MIXED).

    For extensive quantities (mass/vol/enthalpy flow), sums across all active substreams.
    For intensive quantities (vfrac/enthalpy/density), reads the MIXED substream leaf.
    """
    try:
        nd = tree.FindNode(path)
        if nd is None:
            return None, None
        unit = None
        try:
            u = nd.UnitString
            if u:
                unit = str(u)
        except Exception:
            pass
        children = _child_names(nd)
        if not children:
            return nd.Value, unit
        if extensive:
            total = 0.0
            got_any = False
            for sub in children:
                cv, cu = _read_scalar(tree, rf"{path}\{sub}")
                if cv is not None:
                    total += float(cv)
                    got_any = True
                if cu and not unit:
                    unit = cu
            return (total if got_any else None), unit
        # Intensive: prefer MIXED, else first substream child
        pick = "MIXED" if "MIXED" in children else children[0]
        cv, cu = _read_scalar(tree, rf"{path}\{pick}")
        return cv, (cu or unit)
    except Exception:
        return None, None


def _child_names(node: Any) -> list[str]:
    if node is None:
        return []
    try:
        els = node.Elements
        return [els.Item(i).Name for i in range(els.Count)]
    except Exception:
        return []


def _extract_topology_from_tree(tree: Any) -> dict[str, Any]:
    """Read flowsheet block connections from an Aspen COM Tree to classify feeds, products, and internals."""
    streams_node = tree.FindNode(r"\Data\Streams")
    all_streams = _child_names(streams_node)
    blocks_node = tree.FindNode(r"\Data\Blocks")
    all_blocks = _child_names(blocks_node)

    produced_by: dict[str, str] = {}
    consumed_by: dict[str, list[str]] = {}
    block_ports: dict[str, dict[str, list[str]]] = {}

    for b in all_blocks:
        in_streams: list[str] = []
        out_streams: list[str] = []
        ports_node = tree.FindNode(rf"\Data\Blocks\{b}\Ports")
        for pname in _child_names(ports_node):
            pnode = tree.FindNode(rf"\Data\Blocks\{b}\Ports\{pname}")
            connected = _child_names(pnode)
            if not connected:
                continue
            p_up = pname.upper()
            # Heuristic aligned with Aspen port naming: F/IN/FEED/H/C-IN vs P/OUT/D/B/V/L/PRD
            is_in = (
                p_up.startswith("F")
                or "(IN)" in p_up
                or p_up.endswith("IN")
                or p_up in ("H", "C", "HOT", "COLD")
            )
            is_out = (
                "(OUT)" in p_up
                or p_up.endswith("OUT")
                or p_up in ("P", "PROD", "D", "B", "LD", "VD", "LB", "VB", "V", "L", "L1", "L2", "DEC")
            )
            if is_in and not is_out:
                in_streams.extend(connected)
                for s in connected:
                    consumed_by.setdefault(s, []).append(b)
            else:
                out_streams.extend(connected)
                for s in connected:
                    produced_by[s] = b
        block_ports[b] = {"inlets": sorted(set(in_streams)), "outlets": sorted(set(out_streams))}

    # Also cross-check stream-level Ports (SOURCE / DEST) which is authoritative in Aspen trees
    stream_sources: dict[str, str | None] = {}
    stream_dests: dict[str, str | None] = {}
    for s in all_streams:
        src_val, _ = _read_scalar(tree, rf"\Data\Streams\{s}\Ports\SOURCE")
        dst_val, _ = _read_scalar(tree, rf"\Data\Streams\{s}\Ports\DEST")
        src_names = _child_names(tree.FindNode(rf"\Data\Streams\{s}\Ports\SOURCE"))
        dst_names = _child_names(tree.FindNode(rf"\Data\Streams\{s}\Ports\DEST"))
        src_blk = src_names[0] if src_names else (str(src_val) if src_val else produced_by.get(s))
        dst_blk = dst_names[0] if dst_names else (str(dst_val) if dst_val else (consumed_by[s][0] if s in consumed_by else None))
        stream_sources[s] = src_blk
        stream_dests[s] = dst_blk

    feeds = [s for s in all_streams if not stream_sources.get(s) and stream_dests.get(s)]
    products = [s for s in all_streams if stream_sources.get(s) and not stream_dests.get(s)]
    internal = [s for s in all_streams if stream_sources.get(s) and stream_dests.get(s)]
    unconnected = [s for s in all_streams if not stream_sources.get(s) and not stream_dests.get(s)]

    return {
        "blocks": all_blocks,
        "streams": all_streams,
        "boundary_feeds": feeds,
        "boundary_products": products,
        "internal_streams": internal,
        "unconnected_streams": unconnected,
        "block_ports": block_ports,
    }


def extract_topology(runtime: AspenRuntimeManager) -> dict[str, Any]:
    """Read flowsheet block connections to identify boundary feeds, products, and internal streams."""
    return runtime.execute_on_sta(lambda app: _extract_topology_from_tree(app.Tree))


def extract_streams(
    runtime: AspenRuntimeManager,
    *,
    stream_names: list[str] | None = None,
    include_components: bool = True,
) -> dict[str, Any]:
    """Extract verified stream properties (RES_TEMP, RES_PRES, TOT_FLOW, MASSFLMX, MOLEFRAC/FLOW, MASSFRAC/FLOW)."""

    def _work(app: Any) -> dict[str, Any]:
        tree = app.Tree
        snode = tree.FindNode(r"\Data\Streams")
        names = stream_names if stream_names is not None else _child_names(snode)

        scalar_keys = [
            ("temp", "RES_TEMP", False),
            ("pres", "RES_PRES", False),
            ("vfrac", "VFRAC_OUT", False),
            ("mole_flow", "TOT_FLOW", True),
            ("mass_flow", "MASSFLMX", True),
            ("vol_flow", "VOLFLMX", True),
            ("enthalpy_flow", "HMX_FLOW", True),
            ("enthalpy_mole", "HMX", False),
            ("enthalpy_mass", "HMX_MASS", False),
            ("mass_density", "RHOMX_MASS", False),
        ]

        units: dict[str, str] = {}
        streams_out: dict[str, Any] = {}

        for s in names:
            base = rf"\Data\Streams\{s}\Output"
            rec: dict[str, Any] = {}
            for alias, key, is_ext in scalar_keys:
                val, u = _read_stream_metric(tree, rf"{base}\{key}", extensive=is_ext)
                if val is None and key == "VFRAC_OUT":
                    val, u = _read_stream_metric(tree, rf"{base}\VFRAC", extensive=False)
                if val is not None:
                    rec[alias] = val
                if u and alias not in units:
                    units[alias] = u

            if include_components:
                mf_root = tree.FindNode(rf"{base}\MOLEFRAC")
                substreams = _child_names(mf_root) or ["MIXED"]
                sub_data: dict[str, Any] = {}
                for sub in substreams:
                    comp_node = tree.FindNode(rf"{base}\MOLEFRAC\{sub}")
                    comps = _child_names(comp_node)
                    if not comps:
                        continue
                    mole_frac: dict[str, float] = {}
                    mass_frac: dict[str, float] = {}
                    mole_flow_c: dict[str, float] = {}
                    mass_flow_c: dict[str, float] = {}
                    for c in comps:
                        v1, _ = _read_scalar(tree, rf"{base}\MOLEFRAC\{sub}\{c}")
                        v2, _ = _read_scalar(tree, rf"{base}\MASSFRAC\{sub}\{c}")
                        v3, u3 = _read_scalar(tree, rf"{base}\MOLEFLOW\{sub}\{c}")
                        v4, u4 = _read_scalar(tree, rf"{base}\MASSFLOW\{sub}\{c}")
                        if v1 is not None:
                            mole_frac[c] = float(v1)
                        if v2 is not None:
                            mass_frac[c] = float(v2)
                        if v3 is not None:
                            mole_flow_c[c] = float(v3)
                        if v4 is not None:
                            mass_flow_c[c] = float(v4)
                        if u3 and "comp_mole_flow" not in units:
                            units["comp_mole_flow"] = u3
                        if u4 and "comp_mass_flow" not in units:
                            units["comp_mass_flow"] = u4
                    sub_data[sub] = {
                        "mole_frac": mole_frac,
                        "mass_frac": mass_frac,
                        "mole_flow": mole_flow_c,
                        "mass_flow": mass_flow_c,
                    }
                rec["substreams"] = sub_data
            rec["name"] = s
            streams_out[s] = rec

        # Also attach boundary feed / product lists for zero-config balance checks
        topo = _extract_topology_from_tree(tree)
        return {
            "count": len(streams_out),
            "feeds": topo["boundary_feeds"],
            "products": topo["boundary_products"],
            "units": units,
            "streams": streams_out,
        }

    return runtime.execute_on_sta(_work)


def extract_blocks(
    runtime: AspenRuntimeManager,
    *,
    block_names: list[str] | None = None,
    include_stage_profiles: bool = True,
    max_profile_stages: int = 100,
) -> dict[str, Any]:
    """Extract block health, duties, temperatures, pressures, and optional RadFrac stage profiles."""

    def _work(app: Any) -> dict[str, Any]:
        tree = app.Tree
        bnode = tree.FindNode(r"\Data\Blocks")
        names = block_names if block_names is not None else _child_names(bnode)

        scalar_keys = [
            "BLKSTAT",
            "B_TEMP",
            "B_PRES",
            "B_VFRAC",
            "QCALC",
            "DUTY_IN",
            "NET_DUTY",
            "COND_DUTY",
            "REB_DUTY",
            "BRAKE_POWER",
            "DELP",
            "VELOCITY",
            "MOLE_D",
            "MOLE_B",
            "MOLE_RR",
            "MASS_D",
            "MASS_B",
        ]

        units: dict[str, str] = {}
        blocks_out: dict[str, Any] = {}

        for b in names:
            base = rf"\Data\Blocks\{b}\Output"
            rec: dict[str, Any] = {}
            try:
                bn = tree.FindNode(rf"\Data\Blocks\{b}")
                if bn is not None:
                    # HAP_RECORDTYPE / Value on block root typically holds block model type (e.g. RadFrac)
                    btype = getattr(bn, "Value", None)
                    if btype:
                        rec["model_type"] = str(btype)
            except Exception:
                pass

            outputs: dict[str, Any] = {}
            for key in scalar_keys:
                val, u = _read_scalar(tree, rf"{base}\{key}")
                if val is not None:
                    outputs[key] = val
                if u and key not in units:
                    units[key] = u

            msg, _ = _read_scalar(tree, rf"{base}\BLKMSG\1")
            if msg:
                rec["message"] = str(msg)
            rec["outputs"] = outputs

            # Detect stage-indexed column profiles (RadFrac / Extract / PetroFrac)
            if include_stage_profiles:
                bt_node = tree.FindNode(rf"{base}\B_TEMP")
                stage_keys = [k for k in _child_names(bt_node) if k.isdigit()]
                if stage_keys:
                    stages_sorted = sorted(stage_keys, key=lambda x: int(x))[:max_profile_stages]
                    profile: list[dict[str, Any]] = []
                    for stg in stages_sorted:
                        t_v, t_u = _read_scalar(tree, rf"{base}\B_TEMP\{stg}")
                        p_v, p_u = _read_scalar(tree, rf"{base}\B_PRES\{stg}")
                        l_v, _ = _read_scalar(tree, rf"{base}\MOLE_L\{stg}")
                        v_v, _ = _read_scalar(tree, rf"{base}\MOLE_V\{stg}")
                        if t_u and "stage_T" not in units:
                            units["stage_T"] = t_u
                        if p_u and "stage_P" not in units:
                            units["stage_P"] = p_u
                        profile.append(
                            {
                                "stage": int(stg),
                                "T": t_v,
                                "P": p_v,
                                "L_mole": l_v,
                                "V_mole": v_v,
                            }
                        )
                    rec["stage_profile"] = profile
            blocks_out[b] = rec

        return {"count": len(blocks_out), "units": units, "blocks": blocks_out}

    return runtime.execute_on_sta(_work)


def extract_sensitivity(runtime: AspenRuntimeManager, sens_id: str) -> dict[str, Any]:
    """Extract native SENSITIVITY results from \\Data\\Model Analysis Tools\\Sensitivity\\<ID>\\Output\\SENSVAR."""

    def _work(app: Any) -> dict[str, Any]:
        tree = app.Tree
        base = rf"\Data\Model Analysis Tools\Sensitivity\{sens_id}\Output\SENSVAR"
        root = tree.FindNode(base)
        if root is None:
            return {"sens_id": sens_id, "found": False, "rows": []}
        cases = _child_names(root)
        rows: list[dict[str, Any]] = []
        for case in sorted(cases, key=lambda x: int(x) if x.isdigit() else x):
            cnode = tree.FindNode(rf"{base}\{case}")
            cols = _child_names(cnode)
            row: dict[str, Any] = {"case": case}
            for col in cols:
                v, _ = _read_scalar(tree, rf"{base}\{case}\{col}")
                row[col] = v
            rows.append(row)
        return {"sens_id": sens_id, "found": True, "row_count": len(rows), "rows": rows}

    return runtime.execute_on_sta(_work)
