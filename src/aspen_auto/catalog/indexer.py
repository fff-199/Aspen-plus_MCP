"""Local Clean-Room Engine\\Dat\\*.xml schema indexer (runs locally on user's licensed Aspen installation)."""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
from typing import Any
import xml.etree.ElementTree as ET

from ..config import AspenAutoConfig, get_config


def build_local_schema_index(
    config: AspenAutoConfig | None = None,
    *,
    engine_dat_dir: str | Path | None = None,
    output_path: str | Path | None = None,
) -> dict[str, Any]:
    """Scan the user's own local Aspen Plus Engine\\Dat\\*.xml files to generate a local variable dictionary.

    No proprietary Aspen files are bundled with this repository; each user generates their own index locally.
    """
    cfg = config or get_config()
    dat_dir = Path(engine_dat_dir) if engine_dat_dir else cfg.engine_dat_dir
    if dat_dir is None or not dat_dir.exists():
        raise FileNotFoundError(
            "Aspen Plus Engine\\Dat directory not found. Install Aspen Plus locally or set ASPEN_PLUS_ROOT."
        )

    blocks: list[dict[str, Any]] = []
    others: list[dict[str, Any]] = []
    total_vars = 0

    for xml_path in sorted(dat_dir.glob("*.xml")):
        try:
            root = ET.parse(xml_path).getroot()
        except Exception:
            continue

        feats: list[dict[str, str]] = []
        type_counts: Counter[str] = Counter()
        seen: set[str] = set()
        for el in root.iter():
            name = el.attrib.get("name") or el.attrib.get("Name") or el.attrib.get("id")
            ftype = el.attrib.get("type") or el.attrib.get("Type") or el.tag
            if name and name not in seen and name.isascii() and len(name) <= 40:
                if name.isupper() or "_" in name:
                    seen.add(name)
                    feats.append({"name": name, "type": str(ftype)})
                    type_counts[str(ftype)] += 1

        if not feats:
            continue
        total_vars += len(feats)
        entry = {
            "target": xml_path.stem,
            "n_features": len(feats),
            "types": dict(type_counts),
            "features": feats,
        }
        if xml_path.stem.lower().startswith("block"):
            blocks.append(entry)
        else:
            others.append(entry)

    out_p = Path(output_path) if output_path else cfg.local_schema_index_path
    out_p.parent.mkdir(parents=True, exist_ok=True)
    payload = {"blocks": blocks, "others": others}
    out_p.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "indexed": True,
        "engine_dat_dir": str(dat_dir),
        "output_path": str(out_p),
        "block_files": len(blocks),
        "other_files": len(others),
        "total_variables": total_vars,
    }
