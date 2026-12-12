"""Structured post-processing: .rep diagnostics, model dossier, COM extractors, balance checks, and column adapters."""
from pathlib import Path
from typing import Any

from .balances import parse_chemical_formula, verify_balances
from .distillation import (
    DistillationDiagnostics,
    bennett_aeration_factor,
    bennett_clear_liquid_height,
    chilton_colburn_ht_coeff,
    compute_tray_operating_envelope,
    fair_csb_factor,
    onda_1968_mass_transfer,
)
from .dossier import extract_model_dossier
from .extractors import (
    extract_blocks,
    extract_sensitivity,
    extract_streams,
    extract_topology,
)
from .rep_parser import parse_rep_diagnostics


def parse_rep_file(rep_path: str | Path, *, max_items: int = 25) -> dict[str, Any]:
    return parse_rep_diagnostics(rep_path, is_text=False, max_items=max_items)


def parse_rep_text(rep_text: str, *, max_items: int = 25) -> dict[str, Any]:
    return parse_rep_diagnostics(rep_text, is_text=True, max_items=max_items)


__all__ = [
    "DistillationDiagnostics",
    "extract_blocks",
    "extract_model_dossier",
    "extract_sensitivity",
    "extract_streams",
    "extract_topology",
    "parse_chemical_formula",
    "parse_rep_diagnostics",
    "parse_rep_file",
    "parse_rep_text",
    "verify_balances",
]
