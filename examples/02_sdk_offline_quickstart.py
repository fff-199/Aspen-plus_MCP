"""Example 02: Pure offline SDK quickstart (works on Linux, macOS, and Windows with NO Aspen Plus required)."""
from __future__ import annotations

import json
from pathlib import Path

from aspen_auto import AspenAuto


def main() -> None:
    aspen = AspenAuto()

    print("1. Environment health:")
    print(json.dumps(aspen.health(), indent=2))

    print("\n2. Component lookup (built-in Clean-Room handbook):")
    print(json.dumps(aspen.lookup_components(["THF", "WATER", "ACETIC-ACID"]), indent=2))

    print("\n3. Thermodynamic property method selection:")
    sel = aspen.select_property_method(["THF", "H2O"], temp_c=65.0, pres_bar=1.013, process="azeotrope", top_n=3)
    print(json.dumps(sel["recommended_methods"], indent=2))

    print("\n4. Compile declarative Flowsheet IR -> .inp + Step 5.5 preflight:")
    ir_path = Path(__file__).parent / "01_flowsheet_ir_radfrac.json"
    ir = json.loads(ir_path.read_text(encoding="utf-8"))
    compiled = aspen.compile_flowsheet(ir, run_preflight=True)
    print(f"Preflight status: {compiled['preflight']['overall_status']}")
    print(compiled["inp_text"])


if __name__ == "__main__":
    main()
