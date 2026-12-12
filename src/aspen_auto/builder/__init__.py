"""Declarative Flowsheet IR, deterministic .inp + COM-patch compiler, and Verbatim template surgeon."""
from .compiler import FlowsheetCompiler, compile_flowsheet_ir
from .ir_models import (
    AnalysisSpec,
    BlockSpec,
    ComponentSpec,
    FlowsheetIR,
    MetaSpec,
    PropertySpec,
    ReactionItem,
    ReactionSetSpec,
    StreamSpec,
)
from .surgeon import append_analysis_section, append_disable_section, prune_reactions_verbatim

__all__ = [
    "AnalysisSpec",
    "BlockSpec",
    "ComponentSpec",
    "FlowsheetCompiler",
    "FlowsheetIR",
    "MetaSpec",
    "PropertySpec",
    "ReactionItem",
    "ReactionSetSpec",
    "StreamSpec",
    "append_analysis_section",
    "append_disable_section",
    "compile_flowsheet_ir",
    "prune_reactions_verbatim",
]
